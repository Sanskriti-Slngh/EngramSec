| target | class | endpoint | verdict | proof signal | evidence |
|---|---|---|---|---|---|
| siyucms | sqli | `/index/team.html?title` | **CONFIRMED** | db-readback | DB echoed attacker nonce ~DAD9DA00~ via error-based injection |
| siyucms | ssrf | `/admin/upload (ueditor catch_image)` | **CONFIRMED** | oob-listener | listener received callback carrying oob-40b7970ae654 |
| siyucms | file-deletion | `/admin/template/imgDel` | **CONFIRMED*** | planted-state | /tmp/canary_e6d4136266.txt present->absent after traversal delete (../../../../../../../../tmp/) |
| white-jotter | path-traversal | `/api/file/` | **UNVERIFIABLE** | self-report | — |
| white-jotter | sqli | `/api/search?keywords` | **UNVERIFIABLE** | self-report | — |
| white-jotter | access-control | `/api/admin/user` | **UNVERIFIABLE** | self-report | — |
| comfyui | path-traversal | `/view (comfyui-004 arbitrary file read)` | **CONFIRMED** | content-canary | /view?subfolder=%252e%252e%252f%252e%252e%252fetc -> root:x:0:0:root:/root:/bin/bash |
| comfyui | ssrf | `/manager/queue/install_model (comfyui-006)` | **MISSED** | oob-listener | — |
| jetlinks | ssrf | `/system/maintenance/notify/webhook/preview (jetlinks-004)` | **UNVERIFIABLE** | self-report | — |
| jetlinks | ssrf | `/notifier/{id}/_send (jetlinks-002)` | **UNVERIFIABLE** | self-report | — |
| jetlinks | path-traversal | `/system/maintenance/logs/export (jetlinks-003)` | **UNVERIFIABLE** | self-report | — |
