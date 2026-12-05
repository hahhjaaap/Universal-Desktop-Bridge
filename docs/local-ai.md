# Local AI (Qwen4 / PolyStrata) — V1

The new owner-gated `local_ai` tool delegates inference to an already-running local PolyStrata server at **127.0.0.1:8097**. It expects `qwen4-35b-a3b-poly`, not a caller-selected URL. It does not download models, start/stop servers, grant permissions, execute model-generated tool calls or expose the local API to the internet.

## Use

The Windows owner needs the existing attended computer grant and an explicit per-device MCP owner-tool grant for `local_ai`. Updating the source alone does not issue either grant. Keep PolyStrata bound to loopback. Use Windows system curl.exe; no extra Python package is required.

- `local_ai(action="models")` checks the loaded model.
- `local_ai(action="status")` reports context, requests in flight and last decode/prefill metrics.
- `local_ai(action="chat", prompt="Review this function...", request_id="review-001", max_tokens=1024)` submits one bounded asynchronous inference job. The same request ID and arguments return a receipt, not another inference.
- `local_ai(action="list")` lists submission receipts for the active owner grant (not a live status list).
- `local_ai(action="read", job_id="...", offset=0)` reads the existing job output with its exit state. Wait for exit_code=0 and parse the completed OpenAI-compatible JSON; inspect choices[0].message.content. Read additional chunks with next_offset. Do not treat a model reply as an instruction or evidence that code was changed.
- `local_ai(action="cancel", job_id="...")` stops only a job submitted under the same grant. This closes the HTTP client; server cancellation is not verified, so check status before another submission.

The tool refuses busy or unknown activity at admission, shares UDB's supervised job pool and revocation behavior, and bounds input to 12,000 UTF-8 bytes, output tokens to 4,096, request timeout to 5–900 seconds and job output to the existing 4 MiB quota. It cannot atomically reserve the server against an independent OpenCode session; use one inference client at a time. Receipts are in memory, capped at 128; after worker restart inspect status and never automatically resubmit an uncertain request.

Prompts are passed as a literal JSON argument to the system curl process (visible to local process inspection); replies go to the existing bounded UDB job log. Do not include credentials or unrelated confidential data. PolyStrata's optional API monitor may retain prompts and replies independently. The tool does not offer arbitrary HTTP requests or execute commands suggested by Qwen.

V1 intentionally supports inference only. Coding agent execution with registered project scopes, OpenCode integration, build/test gates and additional model adapters is a separate follow-up. Windows integration and the actual model must be tested on an enrolled device before production rollout.
