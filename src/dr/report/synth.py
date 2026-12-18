"""M4 — synthesis: verified claims -> a cited report.

The outline is deterministic: one section per planned subquestion, verified claims
assigned to sections by embedding similarity. The writer model only writes prose, and
it may cite only the claim ids it was given. Code owns the headings, the contested
table, the rejected appendix and the source list — a field the model fills is a field
it can invent.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date
from typing import TYPE_CHECKING, Any

from ..brief import parse_brief
from ..budget import BudgetExceeded
from ..claims import MAX_CHUNKS_PER_PAGE
from ..clean.triples import normalize_triple
from ..llm import LLMError
from ..prompting import load_prompt, resolve_prompt

if TYPE_CHECKING:
    from ..pipeline import Ctx

CITE = re.compile(r"\[(EV-\d{5})\]")
SECTION_BATCH = 10
MAX_OUTPUT_TOKENS = 1800

SECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "body": {"type": "string"},
    },
    "required": ["title", "body"],
    "additionalProperties": False,
}

SYSTEM = load_prompt("writer", "section")
CONTINUE = load_prompt("writer", "continue")


# ---------------------------------------------------------------- selection
def _claims(store, project: str) -> list[dict[str, Any]]:
    rows = store.conn.execute(
        "SELECT cl.id, cl.subject, cl.predicate, cl.object, cl.quote, cl.confidence,"
        " cl.evidence_id, cl.contested, cl.status, cl.verify_note, cl.source_page,"
        " p.title, p.url, p.domain, p.published_date, p.sha AS source_sha, p.fetched_at"
        " FROM claims cl LEFT JOIN pages p ON p.id = cl.source_page"
        " WHERE cl.project = ? ORDER BY cl.id",
        (project,),
    ).fetchall()
    return [dict(r) for r in rows]


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _words(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[a-zA-Z0-9]+", text) if len(w) > 3}


def _assign_by_words(claims, subquestions) -> dict[int, list[dict[str, Any]]]:
    buckets: dict[int, list[dict[str, Any]]] = {i: [] for i in range(len(subquestions))}
    focus = [_words(sq["question"]) for sq in subquestions]
    for claim in claims:
        words = _words(f"{claim['subject']} {claim['predicate']} {claim['object']}")
        scores = [len(words & f) for f in focus]
        if scores and max(scores) > 0:
            best = max(range(len(scores)), key=lambda i: scores[i])
            buckets[best].append(claim)
    return buckets


def _assign(claims, subquestions, ctx: Ctx) -> dict[int, list[dict[str, Any]]]:
    """Each claim goes to the subquestion it is closest to, so sections cover the plan."""
    if not claims or not subquestions:
        return {}
    texts = [f"{c['subject']} — {c['predicate']} — {c['object']}" for c in claims]
    questions = [sq["question"] for sq in subquestions]

    claim_vecs: list[list[float]] = []
    try:
        for start in range(0, len(texts), 32):
            claim_vecs.extend(ctx.llm.embed(texts[start: start + 32]))
        question_vecs = ctx.llm.embed(questions)
    except BudgetExceeded as exc:
        ctx.budget_limited = True
        ctx.log(f"  embeddings stopped at budget limit ({str(exc)[:80]}); assigning by word overlap")
        return _assign_by_words(claims, subquestions)
    except LLMError as exc:
        ctx.log(f"  embeddings unavailable ({str(exc)[:80]}); assigning claims by word overlap")
        return _assign_by_words(claims, subquestions)
    if len(claim_vecs) != len(claims) or len(question_vecs) != len(questions):
        ctx.log("  embeddings returned an incomplete batch; assigning claims by word overlap")
        return _assign_by_words(claims, subquestions)
    dimensions = {len(vector) for vector in claim_vecs + question_vecs}
    if len(dimensions) != 1 or 0 in dimensions:
        ctx.log("  embeddings returned inconsistent dimensions; assigning claims by word overlap")
        return _assign_by_words(claims, subquestions)

    buckets: dict[int, list[dict[str, Any]]] = {i: [] for i in range(len(subquestions))}
    for claim, vector in zip(claims, claim_vecs, strict=False):
        scores = [_cos(vector, q) for q in question_vecs]
        best = max(range(len(scores)), key=lambda i: scores[i])
        if scores[best] >= ctx.cfg.quality.min_claim_relevance:
            buckets[best].append(claim)
    return buckets


# ---------------------------------------------------------------- writing
def _cards(claims: list[dict[str, Any]]) -> str:
    lines = []
    for claim in claims:
        lines.append(f"[{claim['evidence_id']}] {claim['subject']} | {claim['predicate']} | "
                     f"{claim['object']}")
        lines.append(f"    quote: \"{claim['quote']}\"")
    return "\n".join(lines)


def _clean(text: str) -> str:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    text = "\n".join(lines).replace("**", "").strip()
    return re.sub(r"[ \t]+\n", "\n", text)


def _isolate(text: str, allowed: set[str]) -> tuple[str, list[str], list[str]]:
    """Separate allowed citations from made-up ones, and drop the made-up ones."""
    used: list[str] = []
    unknown: list[str] = []
    for match in CITE.finditer(text):
        (used if match.group(1) in allowed else unknown).append(match.group(1))
    for evidence in sorted(set(unknown)):
        text = text.replace(f"[{evidence}]", "")
    return text.strip(), used, sorted(set(unknown))


def _fully_cited(text: str, allowed: set[str]) -> bool:
    sentences = [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+|\n+", text) if sentence.strip()]
    if not sentences:
        return False
    citation = re.compile(r"\[(EV-\d{5})\]")
    return all(
        any(match.group(1) in allowed for match in citation.finditer(sentence))
        for sentence in sentences
    )


def _strip_uncited(text: str, allowed: set[str]) -> str:
    """Drop sentences that have no allowed citation, keeping the cited prose."""
    paragraphs = []
    for line in text.splitlines():
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", line) if s.strip()]
        kept = [
            sentence for sentence in sentences
            if any(match.group(1) in allowed for match in CITE.finditer(sentence))
        ]
        if kept:
            paragraphs.append(" ".join(kept))
    return "\n\n".join(paragraphs)


def _fallback(claims: list[dict[str, Any]], limit: int = 8) -> str:
    lines = []
    for claim in claims[:limit]:
        lines.append(f"- {claim['subject']} {claim['predicate']} {claim['object']} "
                     f"[{claim['evidence_id']}]")
    return "\n".join(lines)


def _call(ctx: Ctx, question: str, focus: str, claims: list[dict[str, Any]],
          *, continuation: bool) -> tuple[str, str, list[str], list[str], bool, bool]:
    allowed = {c["evidence_id"] for c in claims}
    if getattr(ctx, "budget_limited", False):
        used = [c["evidence_id"] for c in claims[:8]]
        return "", _fallback(claims), used, [], True, True
    system = resolve_prompt(ctx.cfg, "writer", "section", SYSTEM)
    continue_prompt = resolve_prompt(ctx.cfg, "writer", "continue", CONTINUE)
    user = (f"REPORT QUESTION: {question}\n"
            f"SECTION FOCUS: {focus}\n\n"
            f"DELIVERABLE: {ctx.cfg.run.deliverable.kind}; "
            f"AUDIENCE: {ctx.cfg.run.deliverable.audience}; "
            f"TARGET LENGTH: {ctx.cfg.run.deliverable.length}.\n\n"
            f"CLAIMS\n{_cards(claims)}\n\n"
            + (continue_prompt if continuation else "Write the section now."))
    report_cfg = getattr(ctx.cfg, "report", None)
    effort = str(getattr(report_cfg, "reasoning_effort", "none") or "") or None
    for attempt in (1, 2):
        try:
            payload = ctx.llm.structured(
                ctx.cfg.models.writer, system, user, SECTION_SCHEMA,
                schema_name="report_section", max_tokens=MAX_OUTPUT_TOKENS, phase="p6",
                reasoning_effort=effort,
            )
        except BudgetExceeded as exc:
            ctx.budget_limited = True
            ctx.log(f"  writer stopped at budget limit ({str(exc)[:120]})")
            return "", "", [], [], True, True
        except LLMError as exc:
            ctx.log(f"  writer failed ({str(exc)[:120]})")
            return "", "", [], [], True, False
        title = _clean(str(payload.get("title", "")))
        body, used, unknown = _isolate(_clean(str(payload.get("body", ""))), allowed)
        complete = _fully_cited(body, allowed)
        if complete or attempt == 2:
            if not complete:
                trimmed = _strip_uncited(body, allowed)
                if trimmed:
                    body, used, unknown = _isolate(trimmed, allowed)
                    return title, body, used, unknown, False, False
            return title, body, used, unknown, not complete, False
        user += ("\nYour reply had no valid citation. Cite at least one claim id, "
                 "for example [EV-00001], in every sentence. Return the section again.")
    return "", "", [], [], True, False


def _section(ctx: Ctx, question: str, focus: str,
             claims: list[dict[str, Any]]) -> tuple[str, str, list[str], int, int]:
    title = ""
    bodies: list[str] = []
    cited: list[str] = []
    unknown = 0
    fallbacks = 0
    budget_limited = getattr(ctx, "budget_limited", False)
    ordered = sorted(claims, key=lambda c: (-(float(c["confidence"] or 0)), int(c["id"])))
    queue = [ordered[i: i + SECTION_BATCH] for i in range(0, len(ordered), SECTION_BATCH)]
    while queue:
        batch = queue.pop(0)
        continuation = (len(bodies) > 0)
        if budget_limited:
            title_part, body = "", ""
            used: list[str] = []
            bad: list[str] = []
            fallback = True
            budget_hit = True
        else:
            title_part, body, used, bad, fallback, budget_hit = _call(
                ctx, question, focus, batch, continuation=continuation)
        if budget_hit:
            budget_limited = True
        if fallback and not budget_limited and len(batch) > 1 and body:
            mid = len(batch) // 2
            queue[:0] = [batch[:mid], batch[mid:]]
            ctx.log(f"  writer reply unreadable for {len(batch)} claims; retrying as "
                    f"{mid}+{len(batch) - mid}")
            continue
        if fallback:
            fallbacks += 1
            body = _fallback(batch)
            used = [c["evidence_id"] for c in batch[:8]]
        bodies.append(body)
        cited.extend(used)
        unknown += len(bad)
        if title_part and not title:
            title = title_part
    if not title:
        title = focus.rstrip("?")[:80] or "Findings"
    return title, "\n\n".join(b for b in bodies if b), cited, unknown, fallbacks


# ---------------------------------------------------------------- assembly
def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |",
             "|" + "|".join("---" for _ in header) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(cell.replace("|", "/").replace("\n", " ") for cell in row) + " |")
    return "\n".join(lines)


def _source_of(claim: dict[str, Any]) -> str:
    if claim.get("domain"):
        return str(claim["domain"])
    parts = (claim.get("url") or "").split("/")
    return parts[2] if len(parts) > 2 else "unknown"


def _conflict_groups(claims: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Verified claims with the same (subject, predicate) but different objects and domains."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for claim in claims:
        subject, predicate, _ = normalize_triple(
            claim.get("subject") or "", claim.get("predicate") or "",
            claim.get("object") or "",
        )
        if subject and predicate:
            groups.setdefault((subject, predicate), []).append(claim)
    conflicts: list[list[dict[str, Any]]] = []
    for members in groups.values():
        if len(members) < 2:
            continue
        objects = {
            normalize_triple(c.get("subject") or "", c.get("predicate") or "",
                             c.get("object") or "")[2]
            for c in members
        }
        domains = {_source_of(c) for c in members if _source_of(c) != "unknown"}
        if len(objects) > 1 and len(domains) > 1:
            conflicts.append(members)
    return sorted(conflicts, key=lambda group: str(group[0].get("subject") or ""))


def write_report(ctx: Ctx) -> dict[str, Any]:
    store = ctx.store
    project = ctx.cfg.run.project
    question = parse_brief(ctx.cfg.run.question).question or ctx.cfg.run.question.strip()
    subquestions = store.subquestions(ctx.run_id)

    claims = _claims(store, project)
    phase_events = [
        dict(event)
        for event in store.conn.execute(
            "SELECT kind, phase, message FROM run_events WHERE run_id = ?"
            " AND (phase = 'p5' OR kind = 'phase_failed') ORDER BY id",
            (ctx.run_id,),
        ).fetchall()
    ]
    verification_started = any(
        event["phase"] == "p5" and event["kind"] == "phase_started"
        for event in phase_events
    )
    verification_finished = any(
        event["phase"] == "p5" and event["kind"] == "phase_finished"
        for event in phase_events
    )
    verification_started = verification_started or any(
        claim["status"] not in (None, "reported") for claim in claims
    )
    verified = [c for c in claims if c["status"] == "verified"]
    partial = [c for c in claims if c["status"] == "partial"]
    unsupported = [c for c in claims if c["status"] == "unsupported"]
    contradicted = [c for c in claims if c["status"] == "contradicted"]
    rejected = partial + unsupported + contradicted
    unverified = [c for c in claims if c["status"] in (None, "reported")]
    section_questions = subquestions or [{"question": question}]
    assignments = _assign(verified, section_questions, ctx)
    assigned_ids = {
        claim["id"] for assigned in assignments.values() for claim in assigned
    }
    out_of_scope = [claim for claim in verified if claim["id"] not in assigned_ids]
    contested = [
        claim for claim in verified if claim["id"] in assigned_ids and claim["contested"]
    ]
    prose = [
        claim for claim in verified if claim["id"] in assigned_ids and not claim["contested"]
    ]
    buckets = {
        index: [claim for claim in assigned if not claim["contested"]]
        for index, assigned in assignments.items()
    }

    stats: dict[str, Any] = {"writer": ctx.cfg.models.writer, "claims": len(claims),
                             "verified": len(verified), "contested": len(contested),
                             "unverified": len(unverified),
                             "out_of_scope": len(out_of_scope),
                             "used_in_prose": 0, "citations": 0, "unknown_citations": 0,
                             "fallbacks": 0, "sections": 0, "words": 0,
                             "budget_limited": bool(getattr(ctx, "budget_limited", False))}
    if not verified:
        ctx.log("  no supported claims; writing a report that records the verification outcome")
    elif not prose and not contested:
        ctx.log("  no verified claims meet the report relevance threshold")

    ctx.log(f"  {len(prose)} in-scope verified claims in {len(section_questions)} planned sections")

    body_parts: list[str] = []
    cited_all: set[str] = set()
    section_count = 0

    if not claims:
        body_parts.append(
            "## Findings\n\nNo claims were extracted from the fetched sources. "
            "See the coverage report for search and ingestion details."
        )
    elif not verified:
        if not verification_started:
            findings = (
                "Verification was not run, so no extracted claim can be presented as "
                f"verified. {len(unverified)} claim(s) remain unverified."
            )
        elif unverified:
            findings = (
                "Verification did not complete. No verified findings are available; "
                f"{len(unverified)} claim(s) remain unverified."
            )
        else:
            findings = (
                "The verifier returned no supported claims. Rejected claims and verifier "
                "reasons are listed below."
            )
        body_parts.append(f"## Findings\n\n{findings}")
    elif not prose and not contested:
        body_parts.append(
            "## Findings\n\nVerified claims were collected, but none met the configured "
            "relevance threshold for this research question. See the verified claims outside "
            "the report scope below."
        )

    # --- executive summary: the most confident claims from every section
    picks: list[dict[str, Any]] = []
    for index in sorted(buckets):
        picks.extend(sorted(buckets[index], key=lambda c: -(float(c["confidence"] or 0)))[:2])
    picks = picks[:12]
    if picks:
        _, summary, used, bad, fallback, budget_hit = _call(
            ctx, question, "the overall state of the field and the main takeaway",
            picks, continuation=False)
        if budget_hit:
            stats["budget_limited"] = True
        if fallback:
            stats["fallbacks"] += 1
            summary = _fallback(picks)
            used = [c["evidence_id"] for c in picks[:8]]
        stats["unknown_citations"] += len(bad)
        cited_all.update(used)
        body_parts.append("## Summary\n\n" + summary)

    # --- one section per planned subquestion
    for index, subquestion in enumerate(section_questions):
        bucket = buckets.get(index, [])
        if not bucket:
            continue
        title, body, section_used, section_unknown, section_fallbacks = _section(
            ctx, question, subquestion["question"], bucket
        )
        stats["budget_limited"] = bool(
            stats["budget_limited"] or getattr(ctx, "budget_limited", False)
        )
        stats["unknown_citations"] += section_unknown
        stats["fallbacks"] += section_fallbacks
        stats["used_in_prose"] += len(bucket)
        section_count += 1
        cited_all.update(section_used)
        body_parts.append(f"## {section_count}. {title}\n\n{body}")

    # --- numeric/value conflicts across distinct source domains, attributed in prose
    conflict_groups = _conflict_groups(verified)
    stats["conflicts"] = len(conflict_groups)
    if conflict_groups:
        paragraphs = []
        for group in conflict_groups:
            subject = group[0]["subject"]
            predicate = group[0]["predicate"]
            parts = []
            for claim in sorted(group, key=lambda c: (str(c.get("domain") or ""),
                                                       int(c["id"]))):
                domain = _source_of(claim)
                parts.append(
                    f"{domain} reports \"{claim['object']}\" [{claim['evidence_id']}]"
                )
                cited_all.add(claim["evidence_id"])
            paragraphs.append(
                f"Sources disagree on {subject} ({predicate}): "
                + "; ".join(parts) + "."
            )
        body_parts.append(
            "## Conflicting values across sources\n\n"
            + "The verifier supported each of these claims against its own source, but "
            "the sources state different values. Both sides are attributed below.\n\n"
            + "\n\n".join(paragraphs)
        )

    # --- contested claims: code-built table, both sides kept
    if contested:
        lines = ["## Contested claims", "",
                 "These claims passed the quote check and the verifier, but another claim with "
                 "the same subject and relation states a different value. Both sides are kept.",
                 ""]
        rows = []
        for claim in sorted(contested, key=lambda c: (c["subject"] or "", int(c["id"]))):
            rows.append([
                f"{claim['subject']} — {claim['predicate']}",
                str(claim["object"]),
                _source_of(claim),
                claim["evidence_id"],
            ])
            cited_all.add(claim["evidence_id"])
        lines.append(_table(["Subject — relation", "Value", "Source", "Evidence"], rows))
        body_parts.append("\n".join(lines))

    # --- per-subquestion coverage gaps, deterministic and explicit
    gap_cfg = getattr(ctx.cfg, "gap", None)
    min_verified = int(getattr(gap_cfg, "min_verified_per_subquestion", 1))
    try:
        from ..phases.p5b_gaps import coverage_snapshot
        coverage_rows = coverage_snapshot(store, ctx.run_id, project, min_verified)
    except Exception:  # noqa: BLE001 - reporting must not fail on optional provenance
        coverage_rows = []
    passes_run = int((store.run(ctx.run_id) or {}).get("pass_no") or 1)
    stats["passes"] = passes_run
    unresolved = [row for row in coverage_rows if not row["resolved"]]
    stats["unresolved_subquestions"] = len(unresolved)
    if coverage_rows:
        lines = [
            "## Subquestion coverage", "",
            f"Research passes run: {passes_run}. Verified claims are counted per planned "
            "subquestion from claims linked to pages found by its queries.", "",
            "| Subquestion | Verified claims | Status |",
            "|---|---|---|",
        ]
        for row in coverage_rows:
            status = "covered" if row["resolved"] else "coverage gap"
            lines.append(
                f"| {row['question']} | {row['verified_claims']} | {status} |"
            )
        if unresolved:
            lines.extend([
                "",
                f"{len(unresolved)} subquestion(s) still lack the required verified evidence "
                f"after {passes_run} pass(es). The report records this gap and does not "
                "manufacture claims or weaken verification to fill it.",
            ])
        body_parts.append("\n".join(lines))

    if out_of_scope:
        lines = [
            "## Verified claims outside the report scope",
            "",
            "These claims passed verification but fell below the configured relevance threshold "
            "for this research question. They are listed for transparency and are not used in "
            "the findings above.",
            "",
        ]
        rows = [[
            f"{claim['subject']} — {claim['predicate']} — {claim['object']}",
            claim["evidence_id"],
        ] for claim in out_of_scope]
        for claim in out_of_scope:
            cited_all.add(claim["evidence_id"])
        lines.append(_table(["Claim", "Evidence"], rows))
        body_parts.append("\n".join(lines))

    # --- claims the verifier did not support
    if rejected:
        lines = ["## Claims not used", "",
                 "These claims were rejected by verification and do not appear in the text above.",
                 ""]
        rows = [[f"{c['subject']} — {c['predicate']} — {c['object']}",
                 c["status"], c.get("verify_note") or "", c["evidence_id"]] for c in rejected]
        for claim in rejected:
            cited_all.add(claim["evidence_id"])
        lines.append(_table(["Claim", "Verdict", "Verifier reason", "Evidence"], rows))
        body_parts.append("\n".join(lines))

    # --- method and sources
    with_claims = len({c["source_page"] for c in claims if c.get("source_page")})
    if not verification_started:
        interruption = next((
            event["message"] for event in reversed(phase_events)
            if event["kind"] == "phase_failed"
        ), None)
        verification_line = (
            f"- Verification was not run: phase P5 did not start; {len(unverified)} "
            "claim(s) remain unverified and received no verifier verdict."
        )
        if interruption:
            verification_line += f" The preceding phase ended with: `{interruption}`."
    elif verification_finished and not unverified:
        verification_line = (
            f"- Verification completed: {len(verified)} supported, {len(partial)} partial, "
            f"{len(unsupported)} unsupported, and {len(contradicted)} contradicted."
        )
    else:
        verification_line = (
            f"- Verification is incomplete: {len(verified)} supported, {len(partial)} partial, "
            f"{len(unsupported)} unsupported, {len(contradicted)} contradicted, and "
            f"{len(unverified)} still unverified."
        )
    pending_chunks = ctx.store.conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE project = ? AND claim_status = 'pending'",
        (ctx.cfg.run.project,),
    ).fetchone()[0]
    failed_chunks = ctx.store.conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE project = ? AND claim_status = 'failed'",
        (ctx.cfg.run.project,),
    ).fetchone()[0]
    skipped_chunks = ctx.store.conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE project = ? AND claim_status = 'skipped'",
        (ctx.cfg.run.project,),
    ).fetchone()[0]
    salvaged_chunks = ctx.store.conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE project = ?"
        " AND claim_error = 'partial claims salvaged from an output-limited response'",
        (ctx.cfg.run.project,),
    ).fetchone()[0]
    salvage_line = (
        f"- {salvaged_chunks} chunks contain claims salvaged from output-limited responses; "
        "these claims may be incomplete."
        if salvaged_chunks else "- No chunks required claim salvage from output-limited responses."
    )
    profiles = [
        json.loads(row["body"])
        for row in ctx.store.conn.execute(
            "SELECT body FROM notes WHERE run_id = ? AND kind = 'claims_profile' ORDER BY id",
            (ctx.run_id,),
        )
    ]
    if profiles:
        profile = profiles[-1]
        extraction_policy = (
            f"- Latest extraction pass used batches of {profile['batch_chunks']} chunks, "
            f"up to {profile['max_claims_per_chunk']} claims per chunk, and "
            f"{profile['max_quote_words']}-word quotes."
        )
        policy_keys = ("batch_chunks", "max_claims_per_chunk", "max_quote_words")
        mixed_claims = profiles[0]["prior_claims"]
        previous_policy = {
            key: profiles[0][key] for key in policy_keys
        }
        for _earlier, later in zip(profiles, profiles[1:], strict=False):
            next_policy = {key: later[key] for key in policy_keys}
            if next_policy != previous_policy and later["prior_claims"]:
                mixed_claims = max(mixed_claims, later["prior_claims"])
            previous_policy = next_policy
        if mixed_claims:
            extraction_policy += (
                f" {mixed_claims} claims from earlier extraction predate this "
                "recorded policy and may use different limits."
            )
    else:
        extraction_policy = "- Extraction policy metadata was not recorded for this run."
    digest_cfg = getattr(ctx.cfg, "digest", None)
    max_chunks_per_page = int(getattr(digest_cfg, "max_chunks_per_page", MAX_CHUNKS_PER_PAGE))
    method = [
        "## Method and limits", "",
        f"- Corpus: {with_claims} pages, chunked and embedded; {len(claims)} claims extracted.",
        f"- Chunk selection: capped at {max_chunks_per_page} relevance-ranked chunks per source.",
        f"- Claim extraction completion: {pending_chunks} chunks pending, "
        f"{failed_chunks} chunks failed, and {skipped_chunks} lower-ranked chunks skipped.",
        extraction_policy,
        salvage_line,
        "- Every claim passed a code check that its quote exists in the stored chunk.",
        verification_line,
        f"- {len(prose)} relevant supported claims are used in findings; {len(out_of_scope)} "
        "supported but lower-relevance claims are listed separately.",
        "- Contested claims are listed separately; rejected claims are listed in the appendix.",
        f"- Writer model: `{ctx.cfg.models.writer}`. The outline, citations and tables were "
        "produced by code.",
        "- This report describes what the collected sources say. It is not independent fact-checking.",
    ]
    body_parts.append("\n".join(method))

    by_ev = {c["evidence_id"]: c for c in claims}
    pages_seen: dict[str, dict[str, Any]] = {}
    for evidence, claim in sorted(by_ev.items()):
        key = claim.get("url") or claim.get("domain") or "unknown"
        page = pages_seen.setdefault(key, {"title": claim.get("title") or key,
                                            "url": claim.get("url") or "",
                                            "source_sha": claim.get("source_sha"),
                                            "fetched_at": claim.get("fetched_at"),
                                            "ids": []})
        page["ids"].append(evidence)
    sources = [
        "## Sources", "",
        "Sources below contributed extracted claims; inclusion is not a verifier "
        "endorsement and does not imply a claim was used in findings.", "",
    ]
    for page in pages_seen.values():
        content_hash = page["source_sha"] or "unavailable"
        fetched_at = page["fetched_at"] or "unknown"
        sources.append(f"- **{page['title']}** — {page['url']}  \n"
                       f"  Evidence: {', '.join(page['ids'])} · captured: {fetched_at} · "
                       f"source snapshot SHA-256: `{content_hash}`")
    body_parts.append("\n".join(sources))

    header = ["# Cited research report", "",
              f"**Question:** {question}", "",
              f"_{ctx.cfg.run.project} · run `{ctx.run_id}` · {date.today().isoformat()} · "
              f"{len(verified)} verified claims from {with_claims} sources_", ""]

    report = "\n".join(header) + "\n" + "\n\n".join(body_parts) + "\n"
    out_dir = ctx.paths.run_dir(ctx.run_id)
    (out_dir / "report.md").write_text(report, encoding="utf-8")

    stats.update({"sections": section_count, "citations": len(cited_all),
                  "words": len(report.split()), "bytes": len(report.encode("utf-8"))})
    stats["budget_limited"] = bool(
        stats["budget_limited"] or getattr(ctx, "budget_limited", False)
    )
    store.conn.execute(
        "INSERT INTO notes (run_id, ts, kind, body) VALUES (?,?,?,?)",
        (ctx.run_id, store.now(), "report", json.dumps(stats)),
    )
    store.conn.commit()
    ctx.log(f"  report: {stats['sections']} sections, {len(cited_all)} citations, "
            f"{stats['words']} words -> report.md")
    return stats
