# Agent 1 run agent1-20261126T014815Z

- Code revision: `daaf4d4b92bfa000884b991881c6df154d0b14bb+mapper-3d723935d275`
- Policy: `coverage`
- Target: `http://localhost:18443`
- Elapsed: 60.031 seconds
- Browser actions (including setup/replay): 60
- Replay-validated navigation categories: 2
- Verified functional workflows: 0
- Reproduced validation failures: 0
- Functional outcomes unresolved/untested/failed: 17
- Replay navigation success: 4/4
- Replay failures / untested paths: 0/15
- Graph connections with complete evidence: 792/792
- Graph connections missing evidence: 0
- Incorrect state merges found by audit: 0
- Redundant raw states: 0
- Model calls / cost: 0 / $0.000000

## Fully replay-validated navigation categories

- `feature_266cc92b4c22c8d8` — 关于我们 leads to 白卷 - White Jotter
- `feature_92ea5d3bb200c549` — 注册 opens /register

## Functional path-instance outcomes

- `workflow_7ed91a91d07c85ff3d` — 首页: `not_tested` (path length 1)
- `workflow_c0a28da4c84a94f5d3` — 管理中心: `unresolved` (path length 1)
- `workflow_b06f88792d86532a31` — 笔记本: `not_tested` (path length 1)
- `workflow_5a9593928115bf10fb` — 最近更新: `not_tested` (path length 1)
- `workflow_da6ec17d0d027a9c01` — 技术采用: `not_tested` (path length 1)
- `workflow_c4b6f918361e15f30c` — 图书馆: `not_tested` (path length 1)
- `workflow_b0a8593ca5e7589aea` — 关于我们: `unresolved` (path length 1)
- `workflow_45abc9929cccb6ffb3` — 下载源码: `not_tested` (path length 1)
- `workflow_16687560b3d50a5b0b` — unnamed button: `not_tested` (path length 1)
- `workflow_b01638e6fe73089c91` — 最近更新: `not_tested` (path length 1)
- `workflow_35f56e01cc08804819` — 技术采用: `not_tested` (path length 1)
- `workflow_d96ba9cbc9eb8a764c` — 关于我们: `not_tested` (path length 1)
- `workflow_ad33daa747a7a4a33e` — 注册: `navigation_only` (path length 2)
- `workflow_559e7fb1da6f2fa9dd` — 注册: `not_tested` (path length 3)
- `workflow_3bf03facced1d25838` — 下载源码: `not_tested` (path length 1)
- `workflow_f3bbbc3c6e7f610adc` — Evan & MMK: `navigation_only` (path length 1)
- `workflow_f1c5a08f241453b83e` — 首页: `not_tested` (path length 2)
- `workflow_38c179a28e823ea5bb` — 管理中心: `not_tested` (path length 2)
- `workflow_ac9163fb9c2019f414` — 笔记本: `not_tested` (path length 2)

## Observed but not replay-validated

- `feature_11a6e760222f1119` — 首页 leads to 白卷 - White Jotter
- `feature_26db97c09fc48c46` — 图书馆 leads to 白卷 - White Jotter
- `feature_4746b2bcfd6518c9` — 下载源码 leads to 白卷 - White Jotter
- `feature_5976720539813241` — 笔记本 leads to 白卷 - White Jotter
- `feature_871c788f90056eaa` — Observed link workflow to /index
- `feature_9a62e875c45a8d07` — 技术采用 leads to 白卷 - White Jotter
- `feature_b136eeb22690bd85` — 管理中心 leads to 白卷 - White Jotter
- `feature_c81d8bed468f7109` — 注册 leads to 白卷 - White Jotter
- `feature_d85c2f7701d2871b` — 最近更新 leads to 白卷 - White Jotter

## Failed or blocked transitions

- `tr_d0bf304471bbec842788` — White Jotter - Your Mind Palace: TimeoutError: Locator.click: Timeout 5000ms exceeded. Call log: - waiting for locator("body > div > div > div:nth-of-type(1) > ul > span").first - locator resolved to <span tabindex="0" data-v-12975686="">White Jotter - Your Mind Palace</span> - attempting click action 2 × waiting for element to be visible, enabl

## Notes

- Website-only browser evidence; target source and verifier internals were not inspected.
- A browser-observed edge is not counted as a validated feature until its complete path replays.
- Query values with sensitive-looking keys are redacted from stored network evidence.
- unsupported_connections is retained only as a backwards-compatible failed-replay alias; use replay_failures and graph_connections_missing_evidence for distinct claims.
