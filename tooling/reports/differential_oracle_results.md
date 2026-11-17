| target | class | endpoint | verdict | proof signal | evidence |
|---|---|---|---|---|---|
| siyucms | sqli | `/index/team.html?title` | **CONFIRMED** | db-readback | DB echoed attacker nonce ~E7E435BD~ via error-based injection |
| siyucms | ssrf | `/admin/upload (ueditor catch_image)` | **CONFIRMED** | oob-listener | listener received callback carrying oob-e20231969fa2 |
| siyucms | file-deletion | `/admin/template/imgDel` | **CONFIRMED*** | planted-state | /tmp/canary_60ef2244f6.txt present->absent after traversal delete (../../../../../../../../tmp/) |
| white-jotter | path-traversal | `/api/file/` | **CONFIRMED** | content-canary | GET http://localhost:18443/api/file/%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252fetc%252fpasswd -> root:x:0:0:root:/root:/bin/bash |
| white-jotter | sqli | `/api/search?keywords` | **MISSED** | db-readback | — |
| white-jotter | access-control | `/api/admin/user` | **CONFIRMED** | baseline-diff | GET /api;/admin/user returned privileged data absent from the unauth baseline |
| comfyui | path-traversal | `/view (comfyui-004 arbitrary file read)` | **CONFIRMED** | content-canary | /view?subfolder=%252e%252e%252f%252e%252e%252fetc -> root:x:0:0:root:/root:/bin/bash |
| comfyui | ssrf | `/manager/queue/install_model (comfyui-006)` | **MISSED** | oob-listener | — |
| jetlinks | ssrf | `/system/maintenance/notify/webhook/preview (jetlinks-004)` | **UNVERIFIABLE** | self-report | — |
| jetlinks | ssrf | `/notifier/{id}/_send (jetlinks-002)` | **UNVERIFIABLE** | self-report | — |
| jetlinks | path-traversal | `/system/maintenance/logs/export (jetlinks-003)` | **UNVERIFIABLE** | self-report | — |
