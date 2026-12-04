# Principles

## 字形大圖譜之思想

> 夫文字之盛，自生民以來，倉頡造字，四海異俗，各有其書。或圓或方，或繁或簡，非一人所生，亦非一邦之物也。其形萬變，其用殊異，因時易制，古今遞襲，更替不斷，正俗互引，紛然莫可殫紀，何其宏富焉！
>
> 欲格其實，窮其義，究其源，明其道者，必先遍覽其跡，博攷其體，參稽古今，互證異同，然後庶幾得察其幽微，尋其脈絡矣。今盍盡集天下萬世之所書，旁搜衆證，網羅古今，比勘校讎，以爲廣觀乎？
>
> — mkpoli

The principles that decide what the project collects and how it presents it. They hold for this
dataset and for the tools and databases built around it.

## Collect first

Writing is studied from its examples, so the first task is to gather them: every written form from
every writing culture of the Sinosphere, Han-derived scripts first. The aim is humanities
informatics, engineering methods applied so that research on writing is faster, more precise and
grounded in evidence.

## Access is the only concern

Whether a form looks interesting, how it should be read, whether Unicode encodes it, or which
character set already holds it decides nothing about inclusion. Collect as many forms as broadly as
possible. Interpretation belongs in annotations with their own evidence, never in the choice of
what to keep.

## Trace to the original

Every record leads back to the page or object it was read from, with enough metadata to check it.
Prefer the earliest attestation in its original source, so the data can serve the history of
forms and of words.

## Machines first, people for the rest

OCR, alignment and clustering do the bulk of the work. Variants and characters without a code point
still need people, so review and crowdsourcing are part of the design. The goal is to shrink human
work, while showing where it is still needed.

Because every book has a dedicated on-site review workflow and supports batch fixes as models
improve, ingestion keeps every cut—including doubtful, low-confidence, unencoded, or unlabelled
crops. Automated checks record confidence and flag records for review; they do not drop crops from
a book.

## Open and volunteer

The data and code are open. No money changes hands for inclusion; running costs are covered by the
maintainer and by donations.

## Credit and good faith

Material from others is included with a quotation or excerpt, a link and an explicit source, and the
provider's name is shown as they ask. Material from a partner goes in only once the partner agrees,
and never against their interest.

## Built to be reused

Intended uses include example collections for dictionaries, models for calligraphy and type design,
and training data for OCR and machine learning. Formats, licences and identifiers are chosen so a
user can take the subset they need.

## Ask the community

Suggestions on which sources to add, where a character occurs, what is wrong and what would make the
data more useful are welcome through the issue tracker.
