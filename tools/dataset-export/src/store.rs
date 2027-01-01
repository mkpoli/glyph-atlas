//! The site's files on R2, then B2 for what R2 lacks, and rows from D1.

use anyhow::{Context, Result, bail};
use bytes::Bytes;
use chrono::Utc;
use hmac::{Hmac, Mac};
use reqwest::{Client, StatusCode};
use serde::de::DeserializeOwned;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap};
use std::sync::Mutex;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};
use tokio::sync::Semaphore;

const ATTEMPTS: u32 = 6;
/// Attempts at a part of a pack before another bucket is asked for it.
const EARLY: u32 = 1;
/// A request that receives nothing for this long, connecting included, is given up and made again.
const SILENCE: Duration = Duration::from_secs(15);
const UNSIGNED: &str = "UNSIGNED-PAYLOAD";

fn hmac(key: &[u8], text: &str) -> Vec<u8> {
    let mut mac = Hmac::<Sha256>::new_from_slice(key).expect("any key length");
    mac.update(text.as_bytes());
    mac.finalize().into_bytes().to_vec()
}

fn retried(status: StatusCode) -> bool {
    status == StatusCode::TOO_MANY_REQUESTS || status.is_server_error()
}

/// Waits before the next attempt: as long as the server asks, up to its limit's five minutes, or a little longer each time.
/// Up to a second is added, so that requests refused together do not return together.
async fn pause(attempt: u32, asked: Option<u64>) {
    let wait = asked.map_or(Duration::from_millis(500 << attempt), |seconds| Duration::from_secs(seconds.min(300)));
    tokio::time::sleep(wait + Duration::from_nanos(Utc::now().timestamp_subsec_nanos().into())).await;
}

/// The body; a refusal counts as one even when its body never arrives.
async fn body_of(status: StatusCode, response: reqwest::Response) -> reqwest::Result<Bytes> {
    match response.bytes().await {
        Err(_) if retried(status) => Ok(Bytes::new()),
        body => body,
    }
}

fn asked_wait(headers: &reqwest::header::HeaderMap) -> Option<u64> {
    headers.get("retry-after")?.to_str().ok()?.trim().parse().ok()
}

pub struct Bucket {
    pub host: String,
    pub region: String,
    pub access_key: String,
    pub secret_key: String,
}

impl Bucket {
    /// The `Authorization` header of a GET for `path`, signed at `stamp` (`20261225T000000Z`).
    fn authorization(&self, path: &str, range: Option<&str>, stamp: &str) -> String {
        let day = &stamp[..8];
        let range_line = range.map(|r| format!("range:{r}\n")).unwrap_or_default();
        let names = if range.is_some() { "host;range;x-amz-content-sha256;x-amz-date" } else { "host;x-amz-content-sha256;x-amz-date" };
        let request = format!(
            "GET\n{path}\n\nhost:{}\n{range_line}x-amz-content-sha256:{UNSIGNED}\nx-amz-date:{stamp}\n\n{names}\n{UNSIGNED}",
            self.host
        );
        let scope = format!("{day}/{}/s3/aws4_request", self.region);
        let to_sign = format!("AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{}", hex::encode(Sha256::digest(request)));
        let key = ["s3", "aws4_request"]
            .iter()
            .fold(hmac(&hmac(format!("AWS4{}", self.secret_key).as_bytes(), day), &self.region), |key, part| hmac(&key, part));
        format!(
            "AWS4-HMAC-SHA256 Credential={}/{scope}, SignedHeaders={names}, Signature={}",
            self.access_key,
            hex::encode(hmac(&key, &to_sign))
        )
    }
}

/// How long the answers of one host took.
#[derive(Default)]
struct Times {
    answers: u32,
    repeated: u32,
    total: Duration,
    slowest: Duration,
}

pub struct Files {
    http: Client,
    name: String,
    buckets: Vec<Bucket>,
    scheme: &'static str,
    /// Which bucket held a pack, so later ranges of it ask that bucket alone.
    held_by: Mutex<HashMap<String, usize>>,
    at_once: Semaphore,
    times: Mutex<BTreeMap<String, Times>>,
    pub requests: AtomicU64,
    pub bytes: AtomicU64,
}

impl Files {
    pub fn new(name: String, buckets: Vec<Bucket>, at_once: usize) -> Result<Self> {
        let http = Client::builder()
            .timeout(Duration::from_secs(120))
            .connect_timeout(Duration::from_secs(10))
            .read_timeout(SILENCE)
            .pool_max_idle_per_host(at_once)
            .build()?;
        Ok(Self { http, name, buckets, scheme: "https", held_by: Mutex::default(), at_once: Semaphore::new(at_once), times: Mutex::default(), requests: 0.into(), bytes: 0.into() })
    }

    fn timed(&self, host: &str, took: Duration, repeated: bool) {
        let mut times = self.times.lock().unwrap();
        let host = times.entry(host.to_owned()).or_default();
        host.answers += 1;
        host.repeated += u32::from(repeated);
        host.total += took;
        host.slowest = host.slowest.max(took);
    }

    /// One line for each host: answers, requests made again, mean and slowest answer.
    pub fn report(&self) -> String {
        let line = |(host, t): (&String, &Times)| {
            format!("{host}: {} answers, {} asked again, mean {:.0?}, slowest {:.1?}", t.answers, t.repeated, t.total / t.answers.max(1), t.slowest)
        };
        self.times.lock().unwrap().iter().map(line).collect::<Vec<_>>().join("\n")
    }

    /// The object, or `range` (start, end exclusive) of it; None when no bucket holds it.
    pub async fn get(&self, key: &str, range: Option<(u64, u64)>) -> Result<Option<Vec<u8>>> {
        let _permit = self.at_once.acquire().await?;
        let known = self.held_by.lock().unwrap().get(key).copied();
        for (index, bucket) in self.buckets.iter().enumerate() {
            if known.is_some_and(|k| k != index) {
                continue;
            }
            // Only packs are read in part, and a pack is the same wherever it is: when one bucket stalls, ask the others early.
            let attempts = if range.is_some() && self.buckets.len() > 1 { EARLY } else { ATTEMPTS };
            let body = match self.get_from(bucket, key, range, attempts).await {
                Err(_) if attempts < ATTEMPTS => {
                    for (_, other) in self.buckets.iter().enumerate().filter(|(other, _)| *other != index) {
                        if let Ok(Some(body)) = self.get_from(other, key, range, EARLY).await {
                            return Ok(Some(body));
                        }
                    }
                    self.get_from(bucket, key, range, ATTEMPTS).await?
                }
                answer => answer?,
            };
            if let Some(body) = body {
                if range.is_some() && known.is_none() {
                    self.held_by.lock().unwrap().insert(key.to_owned(), index);
                }
                return Ok(Some(body));
            }
        }
        Ok(None)
    }

    async fn get_from(&self, bucket: &Bucket, key: &str, range: Option<(u64, u64)>, attempts: u32) -> Result<Option<Vec<u8>>> {
        let path = format!("/{}/{key}", self.name);
        let url = format!("{}://{}{path}", self.scheme, bucket.host);
        let range_header = range.map(|(start, end)| format!("bytes={start}-{}", end - 1));
        for attempt in 0..attempts {
            let last = attempt == attempts - 1;
            let stamp = Utc::now().format("%Y%m%dT%H%M%SZ").to_string();
            let mut request = self
                .http
                .get(&url)
                .header("authorization", bucket.authorization(&path, range_header.as_deref(), &stamp))
                .header("x-amz-content-sha256", UNSIGNED)
                .header("x-amz-date", &stamp);
            if let Some(range) = &range_header {
                request = request.header("range", range);
            }
            self.requests.fetch_add(1, Ordering::Relaxed);
            let asked = Instant::now();
            let answer = async {
                let response = request.send().await?;
                let (status, wait) = (response.status(), asked_wait(response.headers()));
                Ok::<_, reqwest::Error>((status, wait, body_of(status, response).await?))
            };
            let answer = answer.await;
            let took = asked.elapsed();
            let good = answer.as_ref().is_ok_and(|(status, ..)| !retried(*status));
            self.timed(&bucket.host, took, !good);
            match answer {
                Ok((StatusCode::NOT_FOUND, ..)) => return Ok(None),
                Ok((status, _, body)) if status.is_success() => {
                    self.bytes.fetch_add(body.len() as u64, Ordering::Relaxed);
                    let body = body.to_vec();
                    return match range {
                        Some((start, end)) if status == StatusCode::OK => {
                            let part = body.get(start as usize..end as usize).with_context(|| format!("{key} is shorter than {end}"))?;
                            Ok(Some(part.to_vec()))
                        }
                        Some((start, end)) if body.len() as u64 != end - start => bail!("{key} answered {} bytes for {start}..{end}", body.len()),
                        _ => Ok(Some(body)),
                    };
                }
                Ok((status, ..)) if last || !retried(status) => {
                    eprintln!("{key} on {} answered {status} after {took:.1?}, attempt {} of {attempts}", bucket.host, attempt + 1);
                    bail!("{key} on {} answered {status}", bucket.host)
                }
                Ok((status, wait, _)) => {
                    eprintln!("{key} on {} answered {status} after {took:.1?}, asking again", bucket.host);
                    pause(attempt, wait).await
                }
                Err(error) if last => {
                    eprintln!("{key} on {} failed after {took:.1?}, attempt {} of {attempts}", bucket.host, attempt + 1);
                    return Err(error).with_context(|| format!("reading {key} on {}", bucket.host));
                }
                Err(error) => {
                    eprintln!("{key} on {} failed after {took:.1?}, asking again: {:#}", bucket.host, anyhow::Error::from(error));
                    pause(attempt, None).await
                }
            }
        }
        unreachable!("the last attempt returns")
    }

    /// An image from the site itself, the last resort.
    pub async fn get_url(&self, url: &str) -> Result<Vec<u8>> {
        let _permit = self.at_once.acquire().await?;
        for attempt in 0..ATTEMPTS {
            let last = attempt == ATTEMPTS - 1;
            self.requests.fetch_add(1, Ordering::Relaxed);
            let answer = async {
                let response = self.http.get(url).send().await?;
                let (status, wait) = (response.status(), asked_wait(response.headers()));
                Ok::<_, reqwest::Error>((status, wait, body_of(status, response).await?))
            };
            match answer.await {
                Ok((status, _, body)) if status.is_success() => {
                    self.bytes.fetch_add(body.len() as u64, Ordering::Relaxed);
                    return Ok(body.to_vec());
                }
                Ok((status, ..)) if last || !retried(status) => bail!("{url} answered {status}"),
                Ok((_, wait, _)) => pause(attempt, wait).await,
                Err(error) if last => return Err(error).with_context(|| format!("reading {url}")),
                Err(_) => pause(attempt, None).await,
            }
        }
        unreachable!("the last attempt returns")
    }
}

pub struct Database {
    http: Client,
    url: String,
    token: String,
}

impl Database {
    pub fn new(account: &str, database: &str, token: String) -> Result<Self> {
        let http = Client::builder().timeout(Duration::from_secs(90)).build()?;
        Ok(Self { http, url: format!("https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query"), token })
    }

    pub async fn rows<T: DeserializeOwned>(&self, sql: &str, params: Value) -> Result<Vec<T>> {
        let body = serde_json::to_vec(&json!({ "sql": sql, "params": params }))?;
        for attempt in 0..ATTEMPTS {
            let last = attempt == ATTEMPTS - 1;
            let request = self.http.post(&self.url).bearer_auth(&self.token).header("content-type", "application/json").body(body.clone());
            let answer = async {
                let response = request.send().await?;
                let (status, wait) = (response.status(), asked_wait(response.headers()));
                Ok::<_, reqwest::Error>((status, wait, body_of(status, response).await?))
            };
            match answer.await {
                Ok((status, _, body)) if status.is_success() => {
                    return answered(&body).with_context(|| format!("the answer to {sql}"));
                }
                Ok((status, _, body)) if last || !retried(status) => {
                    bail!("D1 answered {status} to {sql}: {}", String::from_utf8_lossy(&body[..body.len().min(500)]))
                }
                Ok((_, wait, _)) => pause(attempt, wait).await,
                Err(error) if last => return Err(error).context("asking D1"),
                Err(_) => pause(attempt, None).await,
            }
        }
        unreachable!("the last attempt returns")
    }
}

/// The rows of a D1 answer. A failed query can answer 200, so only one that says it succeeded counts as read.
fn answered<T: DeserializeOwned>(body: &[u8]) -> Result<Vec<T>> {
    #[derive(serde::Deserialize)]
    #[serde(bound = "T: DeserializeOwned")]
    struct Rows<T> {
        success: bool,
        results: Vec<T>,
    }
    #[derive(serde::Deserialize)]
    struct Answer {
        success: bool,
        #[serde(default)]
        errors: Value,
        #[serde(default)]
        result: Value,
    }
    let answer: Answer = serde_json::from_slice(body)?;
    if !answer.success {
        bail!("D1 refused the query: {}", answer.errors);
    }
    let mut results: Vec<Rows<T>> = serde_json::from_value(answer.result)?;
    match results.pop() {
        Some(rows) if rows.success && results.is_empty() => Ok(rows.results),
        _ => bail!("D1 did not answer one successful result"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A bucket on this machine: it sends half of the body and goes silent, or all of it.
    async fn bucket(stalls: bool) -> (Bucket, std::sync::Arc<AtomicU64>) {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let (host, asked) = (listener.local_addr().unwrap().to_string(), std::sync::Arc::new(AtomicU64::new(0)));
        let count = asked.clone();
        tokio::spawn(async move {
            loop {
                let (mut socket, _) = listener.accept().await.unwrap();
                count.fetch_add(1, Ordering::Relaxed);
                tokio::spawn(async move {
                    let _ = socket.read(&mut [0; 4096]).await;
                    let _ = socket.write_all(b"HTTP/1.1 206 Partial Content\r\nContent-Length: 4\r\n\r\nin").await;
                    if stalls {
                        tokio::time::sleep(Duration::from_secs(60)).await;
                    }
                    let _ = socket.write_all(b"k!").await;
                });
            }
        });
        (Bucket { host, region: "auto".into(), access_key: "a".into(), secret_key: "b".into() }, asked)
    }

    #[tokio::test]
    async fn a_pack_that_stalls_in_one_bucket_is_read_from_the_other() {
        let ((first, asked), (second, answered)) = (bucket(true).await, bucket(false).await);
        let mut files = Files::new("atlas".into(), vec![first, second], 4).unwrap();
        files.scheme = "http";
        files.http = Client::builder().read_timeout(Duration::from_millis(200)).build().unwrap();
        assert_eq!(files.get("packs/a.bin", Some((0, 4))).await.unwrap().unwrap(), b"ink!");
        assert_eq!((asked.load(Ordering::Relaxed), answered.load(Ordering::Relaxed)), (1, 1));
    }

    #[test]
    fn a_failed_query_is_not_an_empty_one() {
        let rows = |body: &str| answered::<Value>(body.as_bytes());
        assert_eq!(rows(r#"{"success":true,"result":[{"success":true,"results":[{"id":1}]}]}"#).unwrap(), [json!({"id": 1})]);
        assert!(rows(r#"{"success":true,"result":[{"success":true,"results":[]}]}"#).unwrap().is_empty());
        assert!(rows(r#"{"success":false,"errors":[{"code":7500}],"result":[]}"#).is_err());
        assert!(rows(r#"{"success":true,"result":[]}"#).is_err());
    }

    #[test]
    fn a_ranged_get_is_signed_as_the_python_client_signs_it() {
        let bucket = Bucket { host: "example.test".into(), region: "auto".into(), access_key: "key".into(), secret_key: "secret".into() };
        let header = bucket.authorization("/bucket/packs/a.bin", Some("bytes=0-9"), "20261225T010203Z");
        assert!(header.starts_with("AWS4-HMAC-SHA256 Credential=key/20261225/auto/s3/aws4_request, SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, Signature="));
        assert!(header.ends_with(EXPECTED), "{header}");
    }

    const EXPECTED: &str = "bf029b067441a044b1524fc184b480e6207e016a5bf669976c56f2cef97ccacb";
}
