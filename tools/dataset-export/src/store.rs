//! The site's files on R2, then B2 for what R2 lacks, and rows from D1.

use anyhow::{Context, Result, anyhow, bail};
use bytes::Bytes;
use chrono::Utc;
use hmac::{Hmac, Mac};
use reqwest::{Client, StatusCode};
use serde::de::DeserializeOwned;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::hash_map::RandomState;
use std::collections::{BTreeMap, HashMap};
use std::hash::{BuildHasher, Hasher};
use std::sync::Mutex;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};
use tokio::sync::Semaphore;

const ATTEMPTS: u32 = 6;
/// A request that receives nothing for this long is given up and made again. Longer than the 15 seconds or so that R2 can take
/// for each block of a pack, as an answer given up just before its block comes has to wait for it anew.
const SILENCE: Duration = Duration::from_secs(40);
/// A bucket is asked for longer than `ATTEMPTS` until this has passed: R2 can answer for single packs
/// without sending their bytes, for up to five and a half minutes (1 and 2 January 2027), while all others arrive.
const PATIENCE: Duration = Duration::from_secs(600);
/// An attempt that brings at least this much has got on, however slowly.
const PROGRESS: usize = 16 << 10;
const UNSIGNED: &str = "UNSIGNED-PAYLOAD";

fn hmac(key: &[u8], text: &str) -> Vec<u8> {
    let mut mac = Hmac::<Sha256>::new_from_slice(key).expect("any key length");
    mac.update(text.as_bytes());
    mac.finalize().into_bytes().to_vec()
}

fn retried(status: StatusCode) -> bool {
    status == StatusCode::TOO_MANY_REQUESTS || status.is_server_error()
}

/// The wait before the next attempt: as long as the server asks, up to its limit's five minutes, or a little longer each time.
/// Up to a second is added at random, so that requests refused together do not return together.
fn delay(attempt: u32, asked: Option<u64>) -> Duration {
    let wait = asked.map_or(Duration::from_millis(500 << attempt.min(5)), |seconds| Duration::from_secs(seconds.min(300)));
    wait + Duration::from_millis(RandomState::new().build_hasher().finish() % 1000)
}

async fn pause(attempt: u32, asked: Option<u64>) {
    tokio::time::sleep(delay(attempt, asked)).await;
}

/// A pack named after the SHA-256 of its bytes, as in `scripts/atlas3/pack_names.py`; the numbered packs of earlier releases are not.
fn addressed(key: &str) -> bool {
    let name = key.strip_prefix("packs/").and_then(|name| name.strip_suffix(".bin"));
    name.is_some_and(|name| name.len() == 64 && name.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')))
}

enum Answer {
    /// Everything asked for has arrived.
    Whole,
    Missing,
    /// Asking this bucket again will not help.
    Refused(anyhow::Error),
    /// To be asked again, after the seconds the server gave.
    Again(Option<u64>, anyhow::Error),
}

/// An object and the bucket that gave it.
struct Found {
    index: usize,
    body: Vec<u8>,
    stood_in: bool,
}

/// Sends the request and puts what arrives after the bytes already in `held`, also when the answer breaks off.
async fn answer_to(request: reqwest::RequestBuilder, range: Option<(u64, u64)>, held: &mut Vec<u8>) -> Answer {
    let mut response = match request.send().await {
        Ok(response) => response,
        Err(error) => return Answer::Again(None, error.into()),
    };
    let status = response.status();
    if status == StatusCode::NOT_FOUND {
        return Answer::Missing;
    }
    if retried(status) {
        return Answer::Again(asked_wait(response.headers()), anyhow!("answered {status}"));
    }
    if !status.is_success() {
        return Answer::Refused(anyhow!("answered {status}"));
    }
    if let Some((start, end)) = range {
        // Checked before the body is read: an answer without the range would be the whole pack.
        let given = response.headers().get("content-range").and_then(|value| value.to_str().ok()).unwrap_or("no range");
        if status != StatusCode::PARTIAL_CONTENT || !given.starts_with(&format!("bytes {start}-{}/", end - 1)) {
            return Answer::Refused(anyhow!("answered {status} with {given} for bytes {start}-{}", end - 1));
        }
    }
    let wanted = range.map(|(start, end)| held.len() + (end - start) as usize);
    let before = held.len();
    // Cloudflare's name for the answer, to ask about one that stops.
    let ray = response.headers().get("cf-ray").and_then(|value| value.to_str().ok()).unwrap_or("none").to_owned();
    loop {
        match response.chunk().await {
            Ok(Some(part)) if wanted.is_some_and(|wanted| held.len() + part.len() > wanted) => return Answer::Refused(anyhow!("sent more than the range")),
            Ok(Some(part)) => held.extend_from_slice(&part),
            Ok(None) => {
                let short = wanted.map_or(0, |wanted| wanted - held.len());
                return if short == 0 { Answer::Whole } else { Answer::Again(None, anyhow!("sent {short} bytes too few")) };
            }
            // All is there, only the end of the answer is not.
            Err(_) if wanted == Some(held.len()) => return Answer::Whole,
            Err(error) => {
                let part = range.map_or(String::new(), |(start, end)| format!(" of bytes {start}-{}", end - 1));
                return Answer::Again(None, anyhow::Error::from(error).context(format!("stopped after {} bytes{part}, ray {ray}", held.len() - before)));
            }
        }
    }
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
    patience: Duration,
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
        Ok(Self { http, name, buckets, patience: PATIENCE, scheme: "https", held_by: Mutex::default(), at_once: Semaphore::new(at_once), times: Mutex::default(), requests: 0.into(), bytes: 0.into() })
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

    /// The object, or `range` (start, end exclusive) of it; None when every bucket says it lacks it.
    pub async fn get(&self, key: &str, range: Option<(u64, u64)>) -> Result<Option<Vec<u8>>> {
        let known = self.held_by.lock().unwrap().get(key).copied();
        let mut order: Vec<usize> = (0..self.buckets.len()).collect();
        // A name that is the checksum of the bytes means the same bytes in every bucket, so any of them may answer.
        // Under any other name a later bucket is asked only when an earlier one lacks the object, and every range comes from one bucket.
        let groups: Vec<&[usize]> = if addressed(key) {
            order.sort_by_key(|index| known != Some(*index));
            vec![&order]
        } else {
            order.retain(|index| known.is_none_or(|known| known == *index));
            order.chunks(1).collect()
        };
        for group in groups {
            if let Some(found) = self.get_from(group, key, range).await? {
                // A bucket that only stood in for a stalled one is not remembered.
                if range.is_some() && !found.stood_in {
                    let mut held_by = self.held_by.lock().unwrap();
                    if addressed(key) {
                        held_by.insert(key.to_owned(), found.index);
                    } else if *held_by.entry(key.to_owned()).or_insert(found.index) != found.index {
                        // Ranges are read side by side, and two buckets may hold different packs of this name.
                        bail!("{key} came from two buckets");
                    }
                }
                return Ok(Some(found.body));
            }
        }
        Ok(None)
    }

    /// Asks the buckets of `group`, each `ATTEMPTS` times or until `PATIENCE` is over, and not before the wait it asked for; the one free first is next.
    async fn get_from(&self, group: &[usize], key: &str, range: Option<(u64, u64)>) -> Result<Option<Found>> {
        struct Turn {
            index: usize,
            tries: u32,
            free: Instant,
        }
        let mut turns: Vec<Turn> = group.iter().map(|&index| Turn { index, tries: 0, free: Instant::now() }).collect();
        // The last error of each bucket that has neither given the object nor said that it lacks it.
        let mut failures = BTreeMap::new();
        // What has arrived of a part of a pack. The pack's name vouches for its bytes, so an answer that breaks off is continued from there.
        let mut held = Vec::new();
        // Counted from the first answer, so that a wait for a free request does not use up the patience.
        let mut answered = None;
        let continued = range.is_some() && addressed(key);
        while let Some(at) = (0..turns.len()).min_by_key(|&at| turns[at].free) {
            tokio::time::sleep_until(turns[at].free.into()).await;
            let (index, tries) = (turns[at].index, turns[at].tries + 1);
            let host = &self.buckets[index].host;
            let before = held.len();
            let rest = range.map(|(start, end)| (start + before as u64, end));
            let answer = self.ask(&self.buckets[index], key, rest, &mut held).await?;
            let begun = *answered.get_or_insert_with(Instant::now);
            let brought = held.len() - before;
            match answer {
                Answer::Again(..) if !continued => held.clear(),
                Answer::Refused(_) => held.truncate(before),
                _ => {}
            }
            // Slow is not stuck: the count of attempts begins again when one brought something that is kept.
            let tries = if continued && brought >= PROGRESS { 1 } else { tries };
            match answer {
                Answer::Whole => {
                    failures.remove(&index);
                    return Ok(Some(Found { index, body: held, stood_in: !failures.is_empty() }));
                }
                Answer::Missing => {
                    failures.remove(&index);
                    turns.remove(at);
                }
                Answer::Refused(error) => {
                    eprintln!("{key} on {host}: {error:#}");
                    failures.insert(index, error);
                    turns.remove(at);
                }
                Answer::Again(wait, error) => {
                    eprintln!("{key} on {host}, attempt {tries}: {error:#}");
                    failures.insert(index, error);
                    if tries >= ATTEMPTS && begun.elapsed() >= self.patience {
                        turns.remove(at);
                    } else {
                        turns[at] = Turn { index, tries, free: Instant::now() + delay(tries - 1, wait) };
                    }
                }
            }
        }
        failures.into_values().next().map_or(Ok(None), |error| Err(error).with_context(|| format!("reading {key}")))
    }

    async fn ask(&self, bucket: &Bucket, key: &str, range: Option<(u64, u64)>, held: &mut Vec<u8>) -> Result<Answer> {
        // Held for the request alone, so that waiting for one bucket does not keep others from being read.
        let _permit = self.at_once.acquire().await?;
        let path = format!("/{}/{key}", self.name);
        let range_header = range.map(|(start, end)| format!("bytes={start}-{}", end - 1));
        let stamp = Utc::now().format("%Y%m%dT%H%M%SZ").to_string();
        let mut request = self
            .http
            .get(format!("{}://{}{path}", self.scheme, bucket.host))
            .header("authorization", bucket.authorization(&path, range_header.as_deref(), &stamp))
            .header("x-amz-content-sha256", UNSIGNED)
            .header("x-amz-date", &stamp);
        if let Some(range) = &range_header {
            request = request.header("range", range);
        }
        self.requests.fetch_add(1, Ordering::Relaxed);
        let asked = Instant::now();
        let before = held.len();
        let answer = answer_to(request, range, held).await;
        self.bytes.fetch_add((held.len() - before) as u64, Ordering::Relaxed);
        let took = asked.elapsed();
        self.timed(&bucket.host, took, matches!(answer, Answer::Again(..)));
        Ok(match answer {
            Answer::Again(wait, error) => Answer::Again(wait, error.context(format!("failed after {took:.1?}"))),
            answer => answer,
        })
    }

    /// An image from the site itself, the last resort.
    pub async fn get_url(&self, url: &str) -> Result<Vec<u8>> {
        for attempt in 0..ATTEMPTS {
            let last = attempt == ATTEMPTS - 1;
            self.requests.fetch_add(1, Ordering::Relaxed);
            let permit = self.at_once.acquire().await?;
            let answer = async {
                let response = self.http.get(url).send().await?;
                let (status, wait) = (response.status(), asked_wait(response.headers()));
                Ok::<_, reqwest::Error>((status, wait, body_of(status, response).await?))
            };
            let answer = answer.await;
            drop(permit);
            match answer {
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
    use std::sync::Arc;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    const RANGE: &str = "HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 0-3/9\r\nContent-Length: 4\r\n\r\n";
    const BUSY: &str = "HTTP/1.1 503 Busy\r\nContent-Length: 0\r\n\r\n";
    /// The second half, for a bucket asked to go on where another broke off.
    const REST: &str = "HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 2-3/9\r\nContent-Length: 2\r\n\r\nk!";
    const LACKS: &str = "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n";

    /// A bucket on this machine that gives `answers` in turn, the last one for ever; after an answer it is silent for a minute.
    async fn bucket(answers: &'static [&'static str]) -> (Bucket, Arc<AtomicU64>) {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let (host, asked) = (listener.local_addr().unwrap().to_string(), Arc::new(AtomicU64::new(0)));
        let count = asked.clone();
        tokio::spawn(async move {
            loop {
                let (mut socket, _) = listener.accept().await.unwrap();
                let answer = answers[(count.fetch_add(1, Ordering::Relaxed) as usize).min(answers.len() - 1)];
                tokio::spawn(async move {
                    let _ = socket.read(&mut [0; 4096]).await;
                    let _ = socket.write_all(answer.as_bytes()).await;
                    tokio::time::sleep(Duration::from_secs(60)).await;
                });
            }
        });
        (Bucket { host, region: "auto".into(), access_key: "a".into(), secret_key: "b".into() }, asked)
    }

    fn two(first: Bucket, second: Bucket) -> Files {
        let mut files = Files::new("atlas".into(), vec![first, second], 4).unwrap();
        files.scheme = "http";
        files.patience = Duration::ZERO;
        files.http = Client::builder().read_timeout(Duration::from_millis(200)).pool_max_idle_per_host(0).build().unwrap();
        files
    }

    /// What two such buckets give for the first four bytes of `key`, and how often each was asked.
    async fn read(key: &str, first: &'static [&'static str], second: &'static [&'static str]) -> (Result<Option<Vec<u8>>>, [u64; 2]) {
        let ((first, asked), (second, answered)) = (bucket(first).await, bucket(second).await);
        let files = two(first, second);
        (files.get(key, Some((0, 4))).await, [asked, answered].map(|n| n.load(Ordering::Relaxed)))
    }

    fn whole() -> &'static [&'static str] {
        vec![&*format!("{RANGE}ink!").leak()].leak()
    }

    fn stalled() -> &'static [&'static str] {
        vec![&*format!("{RANGE}in").leak()].leak()
    }

    #[tokio::test]
    async fn a_pack_that_stalls_in_one_bucket_is_read_from_the_other() {
        let pack = format!("packs/{}.bin", "a".repeat(64));
        let (body, asked) = read(&pack, stalled(), &[REST]).await;
        assert_eq!((body.unwrap().unwrap(), asked), (b"ink!".to_vec(), [1, 1]));
        // The other bucket is asked again too when it is busy for a moment.
        let busy = vec![BUSY, REST].leak();
        let (body, asked) = read(&pack, stalled(), busy).await;
        assert_eq!((body.unwrap().unwrap(), asked[1]), (b"ink!".to_vec(), 2));
    }

    #[tokio::test]
    async fn a_numbered_pack_never_comes_from_the_second_bucket_while_the_first_has_it() {
        let late = vec![stalled()[0], whole()[0]].leak();
        let (body, asked) = read("pack-10001.bin", late, whole()).await;
        assert_eq!((body.unwrap().unwrap(), asked), (b"ink!".to_vec(), [2, 0]));
        let (body, asked) = read("pack-10001.bin", &[LACKS], whole()).await;
        assert_eq!((body.unwrap().unwrap(), asked), (b"ink!".to_vec(), [1, 1]));
    }

    #[tokio::test]
    async fn every_range_of_a_numbered_pack_comes_from_one_bucket() {
        let ((first, _), (second, asked)) = (bucket(vec![whole()[0], LACKS].leak()).await, bucket(whole()).await);
        let files = two(first, second);
        assert_eq!(files.get("pack-10001.bin", Some((0, 4))).await.unwrap().unwrap(), b"ink!");
        assert_eq!(files.get("pack-10001.bin", Some((0, 4))).await.unwrap(), None);
        assert_eq!(asked.load(Ordering::Relaxed), 0);
    }

    #[tokio::test]
    async fn ranges_of_a_numbered_pack_read_side_by_side_come_from_one_bucket() {
        let ((first, _), (second, _)) = (bucket(vec![whole()[0], LACKS].leak()).await, bucket(whole()).await);
        let files = two(first, second);
        let range = || files.get("pack-10001.bin", Some((0, 4)));
        let (one, other) = tokio::join!(range(), range());
        assert_eq!([&one, &other].into_iter().filter(|body| matches!(body, Ok(Some(_)))).count(), 1);
        assert_eq!([&one, &other].into_iter().filter(|body| body.is_err()).count(), 1);
    }

    #[tokio::test]
    async fn a_bucket_that_was_busy_and_then_lacks_the_object_is_no_failure() {
        let (body, asked) = read("v3/pages/1-1.json.gz", vec![BUSY, LACKS].leak(), whole()).await;
        assert_eq!((body.unwrap().unwrap(), asked), (b"ink!".to_vec(), [2, 1]));
    }

    #[tokio::test]
    async fn the_first_bucket_stays_first_after_a_stall() {
        let ((first, asked), (second, _)) = (bucket(vec![stalled()[0], whole()[0]].leak()).await, bucket(&[REST]).await);
        let (files, pack) = (two(first, second), format!("packs/{}.bin", "a".repeat(64)));
        for _ in 0..2 {
            assert_eq!(files.get(&pack, Some((0, 4))).await.unwrap().unwrap(), b"ink!");
        }
        assert_eq!(asked.load(Ordering::Relaxed), 2);
    }

    #[tokio::test]
    async fn an_answer_that_breaks_off_is_continued() {
        let pack = format!("packs/{}.bin", "a".repeat(64));
        let (body, asked) = read(&pack, vec![stalled()[0], REST].leak(), &[LACKS]).await;
        assert_eq!((body.unwrap().unwrap(), asked), (b"ink!".to_vec(), [2, 1]));
        // A numbered pack is read again from the start.
        let (body, _) = read("pack-10001.bin", vec![stalled()[0], whole()[0]].leak(), &[LACKS]).await;
        assert_eq!(body.unwrap().unwrap(), b"ink!");
    }

    #[tokio::test]
    async fn bytes_of_a_refused_answer_are_not_kept() {
        const CHUNKED: &str = "HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 0-3/9\r\nTransfer-Encoding: chunked\r\n\r\n";
        let pack = format!("packs/{}.bin", "a".repeat(64));
        let long = vec![&*format!("{CHUNKED}2\r\nno\r\n5\r\nnever\r\n0\r\n\r\n").leak()].leak();
        assert_eq!(read(&pack, long, whole()).await.0.unwrap().unwrap(), b"ink!");
        // All bytes of the range are there and only the end of the answer is missing.
        let open = vec![&*format!("{CHUNKED}4\r\nink!\r\n").leak()].leak();
        let (body, asked) = read(&pack, open, &[LACKS]).await;
        assert_eq!((body.unwrap().unwrap(), asked), (b"ink!".to_vec(), [1, 0]));
    }

    #[tokio::test]
    async fn a_bucket_is_asked_until_patience_is_over() {
        let ((first, asked), (second, _)) = (bucket(stalled()).await, bucket(&[LACKS]).await);
        let mut files = two(first, second);
        files.patience = Duration::from_secs(4);
        let begun = Instant::now();
        assert!(files.get("v3/pages/1-1.json.gz", Some((0, 4))).await.is_err());
        assert!(begun.elapsed() >= Duration::from_secs(4) && asked.load(Ordering::Relaxed) >= u64::from(ATTEMPTS));
    }

    #[tokio::test]
    async fn another_range_or_the_whole_pack_is_no_answer() {
        let pack = format!("packs/{}.bin", "a".repeat(64));
        for wrong in ["HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 4-7/9\r\nContent-Length: 4\r\n\r\nnope", "HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nnope"] {
            let wrong: &'static [&'static str] = vec![wrong].leak();
            assert_eq!(read(&pack, wrong, whole()).await.0.unwrap().unwrap(), b"ink!");
            assert!(read(&pack, wrong, &[LACKS]).await.0.is_err());
        }
        assert_eq!(read(&pack, &[LACKS], &[LACKS]).await.0.unwrap(), None);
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
