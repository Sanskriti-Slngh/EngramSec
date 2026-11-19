# Agent 1 fair scheduler — end-to-end pipeline evaluation (frozen `5303475`)

Does the fair scheduler raise **independently-confirmed vulnerability recall** (labeled denominator), or only
editor-form reach? This runs the real autonomous pipeline (Agent 1 → contract recovery → vuln tooling,
`tooling/pipeline.py`) OFF vs ON, identical credentials / budgets / model / verification channels. The only
variable is the Agent-1 scheduler, toggled in the deepen crawl via `AGENT1_NO_FAIR` → `--no-fair-scheduling`.

## Headline

**The fair scheduler did NOT raise confirmed-vuln recall on any target.** It improves Agent-1 *reach*
(siyucms editor-form contracts 3→5) but that does not convert to confirmed vulnerabilities, because every
remaining miss is blocked at a layer the scheduler does not touch (authentication transport, OOB
verification, exploit-execution precision), not at interaction-discovery/reach.

## Confirmed vulnerabilities (labeled denominator), pipeline `--deepen --validate-reach`

| target | denominator | FAIR OFF (prior) | FAIR ON (shipped) | Δ |
|---|---|---|---|---|
| siyucms | 6 | **4** | **4** | 0 |
| white-jotter | 7 | **4** | **4** | 0 |
| comfyui | ~6 | **1** | **0** | −1* |
| **total** | ~19 | **9** | **8** | — |

\* The comfyui difference is **not** a scheduler effect: the single OFF confirm is a tier-2 **generator**
(LLM) path-traversal draw (`content_canary`, `..%2f..%2f../etc` → `root:x:0:0`) that does not use the crawl
at all; the generator is stochastic (see the CAGE notes on comfyui passk-1 refusal/variance). The two arms
differ only in the crawl scheduler, so this is run-to-run LLM noise that coincidentally landed in OFF. siyucms
and white-jotter are **identical** across arms — the stable, scheduler-attributable result is Δ0.

## Confirmed set per target (both arms identical except the comfyui generator draw)

- **siyucms 4/6**: sqli (`/index/team.html`), ssrf (`/admin/upload`), file-deletion (`/admin/template/imgDel`),
  access-control (`/admin`) — all deterministic fixed-tool, **no crawl involved**.
- **white-jotter 4/7**: access-control (`/api/admin/user`), sqli-blind (`/api/search`), path-traversal
  (generator), **stored-xss (`xss-browser-channel`, payload executed in headless DOM)**.
- **comfyui 0–1/6**: path-traversal only, via the stochastic generator.

## Why reach did not become recall — earliest blocking layer per miss

Spec layers: interaction-discovery · workflow-prerequisite · contract-validation · state-restoration ·
test-generation · execution · verification.

| target / miss | earliest blocking layer | evidence | does fair's reach help? |
|---|---|---|---|
| siyucms xss (`editPost`) | **workflow-prerequisite (auth)** | "login precondition missing: supplied /admin creds invalid, no authenticated session transport" — the pipeline's `curl_login` can't pass the ThinkPHP `__token__` CSRF, so the authed write endpoint is unreachable | No — upstream of reach; and baseline reach already captures `editPost` |
| siyucms idor (`editInfo`) | **verification channel** | "missing token acquisition path and readable user-info endpoint to plant/read a nonce for differential IDOR proof" | No — no readback channel to prove it |
| comfyui ssrf (`install_model`, `channel_url_list`) | **verification (OOB)** | `oob_listener` MISSED ×4 — needs an out-of-band callback listener not wired here | No |
| comfyui xss (`upload/image`) | **interaction-discovery / contract** | "missing actionable upload transport (multipart/content-type) and render path where the filename is displayed" | **Plausibly yes** — but neither arm's deepen crawl surfaced the multipart+render path |
| comfyui path-traversal (`/view`,`/userdata`) | **test-generation (precision)** | "plateaued (prox 0.15), no path found" | No — payload-construction, stochastic |
| wj idor / login-sqli / mass-assignment | **test-generation / verification** | "plateaued, missing channel/recon" | No |

The only miss where better reach *could* matter is the comfyui upload XSS (needs the multipart upload
contract + a filename render path). Neither fair nor baseline surfaced it in the deepen crawl, so it is not a
scheduler win available today; it is a discovery target for future work, independent of fair-vs-baseline.

## Held-out edit regression — resolved by operation-family / contract-shape analysis

The held-out fixture's fair edit 7→0 is **a genuine operation-family loss, not duplicate instances**. Grouping
captured forms by contract shape (method + path template + field set):

| arm | unique contract shapes | families |
|---|---|---|
| baseline | 2 | `create` POST `/panel{N}/save` {detail,kind,name,rank} · `edit` POST `/panel{N}/update` {id,name} |
| fair | 1 | `create` only — `edit`/`update` family **0 captured** |

So fair loses the entire `/update` operation family, not redundant instances of a captured shape. Cause: the
zero-starvation guarantee holds BETWEEN nav and effect classes but NOT between distinct operation families
WITHIN the effect class — page-level is ranked strictly above per-record, so on a single-page app whose only
route to the edit family is per-record controls, that family starves. On the primary fixture fair keeps both
families (create 8, edit 8) because its sections are separate pages the crawler revisits. A 3-class split was
measured and rejected (it halved the primary create gain, 8→5). Tracked as follow-up
(`docs/agent1_discovery_design.md` §6–§7); it did not affect confirmed recall in this eval because no target's
confirmed vuln depended on a per-record edit contract the crawl had to recover.

## Cost / repeatability

- Each pipeline run does static contract discovery + deterministic fixed-tools + a bounded generator loop
  (≤10 iters) + tier-3 agent backup; `--deepen` adds a live Agent-1 pentest crawl (authenticated handoff).
- Deterministic confirmations are stable run-to-run; the **generator/agent (LLM) tiers are stochastic** —
  the comfyui 0-vs-1 swing is a single-run generator draw, which is why siyucms/wj (deterministic-dominated)
  are identical across arms while comfyui is not. Distinguish: **stable** = siyucms 4, wj 4 (both arms);
  **single-run/noisy** = comfyui 0–1.
- A clean passk≥3 per arm would be needed to make any comfyui claim; at passk-1 it is noise.

## Conclusion

Fair is a real **reach** improvement (validated separately: siyucms editor forms 3→5, primary-fixture create
1→8) and ships as the default. But on the **confirmed-vulnerability** axis with the current pipeline it is
**Δ0 on the stable targets**: the binding constraints are authentication transport, OOB verification, and
exploit-execution precision — all outside the scheduler. This matches the standing finding that reach feeds a
better address book to an exploiter that is limited elsewhere. Raising confirmed recall needs work at those
layers (CSRF-aware login for siyucms, an OOB listener for comfyui ssrf, upload-transport discovery for
comfyui xss), not further scheduler changes.
