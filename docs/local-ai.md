# Local AI (PolyStrata)

> **0.17 source reference.** Verify the installed build, actual tool schemas, permissions and deployed services independently. [current source and release status](current-version.md).

The owner-gated `local_ai` tool delegates inference to an already-running local PolyStrata server at **127.0.0.1:8097**. UDB reads the active model ID from the server for each new request. The Windows owner selects and loads the model. Keep the port and local API key consistent across experiments. This tool requires the PolyStrata health, activity, and chat endpoints.

## Pair different local runtimes

The optional local pairing router listens on **127.0.0.1:8107** and exposes the constant model alias `local-active`. Run the module as `python -m udb.local_ai_router serve`. In a second local terminal, register each backend port once and select a pairing:

```powershell
python -m udb.local_ai_router pair qwen --port 8097 --kind strata --strata-preset PATH_TO_PRESET
python -m udb.local_ai_router pair experiment --port 1234
python -m udb.local_ai_router use experiment
python -m udb.local_ai_router status
```

For a backend reporting multiple models, add `--model MODEL_ID` while pairing. The router forwards OpenAI chat and Anthropic messages to runtimes that implement those endpoints. Start models in their own runtime. The router rejects selection changes during an active request. With a PolyStrata pairing it can forward idle unload. Other backends manage their own model lifecycle.

The local user can point a client at the router using the token from `%LOCALAPPDATA%\UDBLocalAI\client.key`. Keep the separate owner token private. To opt UDB into the router, create `local-ai-router.header` in its private home, containing one `Authorization: Bearer <client key>` line. Existing direct PolyStrata setup continues to use `local-ai.header`.

## Use

The Windows owner needs the existing attended computer grant. For a Cloudflare endpoint using explicit per-device Access grants, include `local_ai` or the particular actions needed. Add `local_ai:unload` explicitly to permit unloading. Enrolled owner endpoints use the live Windows permission check. Keep PolyStrata bound to loopback and use Windows system `curl.exe`.

If PolyStrata requires a key, the Windows owner can create `local-ai.header` in the private UDB home with a single `Authorization: Bearer <local token>` line. Use a token of 16–256 URL-safe characters. Keep the file accessible only to the owner account and UDB process. Curl reads it from disk so the token stays out of the command line.

- `local_ai(action="models")` identifies the configured model.
- `local_ai(action="status")` reports whether the model is loaded, context, requests in flight and last decode/prefill metrics.
- `local_ai(action="chat", prompt="Review this function...", request_id="review-001", max_tokens=1024)` submits one bounded asynchronous inference job. Repeating an ID returns the original receipt and model. Use a fresh ID for a new run after switching models. The runtime controls reasoning settings.
- `local_ai(action="list")` lists submission receipts for the active owner grant (not a live status list).
- `local_ai(action="read", job_id="...", offset=0)` reads the existing job output with its exit state. Wait for exit_code=0 and parse the completed OpenAI-compatible JSON; inspect choices[0].message.content. Read additional chunks with next_offset. Do not treat a model reply as an instruction or evidence that code was changed.
- `local_ai(action="cancel", job_id="...")` stops only a job submitted under the same grant. This closes the HTTP client; server cancellation is not verified, so check status before another submission.
- `local_ai(action="unload")` asks an idle server to unload the model, then checks for `loaded: false`. Check GPU and system memory separately if another runtime needs the reclaimed resources.

The tool refuses busy or unknown activity at admission, shares UDB's supervised job pool and revocation behavior, and bounds input to 12,000 UTF-8 bytes, output tokens to 4,096, request timeout to 5–900 seconds and job output to the existing 4 MiB quota. It cannot atomically reserve the server against an independent OpenCode session; use one inference client at a time. Receipts are in memory, capped at 128; after worker restart inspect status and never automatically resubmit an uncertain request.

Prompts are passed as a literal JSON argument to the system curl process (visible to local process inspection); replies go to the existing bounded UDB job log. Do not include credentials or unrelated confidential data. PolyStrata's optional API monitor may retain prompts and replies independently. The tool does not offer arbitrary HTTP requests or execute commands suggested by Qwen.

## Project workflow

For endpoints using explicit owner-tool grants, grant `local_ai_project` or selected actions independently of `local_ai`. The workflow needs a locally registered, writable project, an attended computer grant, and an available Windows Sandbox runtime. Each request works on one existing UTF-8 Python source file of up to 8,000 bytes. The complete prompt must also fit the inference limit above. Keep the project tests under `tests/`.

1. Call `local_ai_project(action="start", request_id="project-001", project="example", path="src/example.py", task="Fix empty input handling")`.
2. Poll `status` with the same request ID. `candidate_ready` includes the proposed diff. The workflow rejects a malformed answer, an ambiguous replacement, or invalid Python syntax.
3. After reviewing the diff, call `validate`. UDB overlays the proposed content on a source snapshot in Windows Sandbox and runs the existing suite. The default runner is `unittest`. Set `test_runner="pytest"` at `start` to use pytest, or `build_package=true` to require an offline `python -m build --no-isolation` after the tests. Those options use dependencies already available in the selected Sandbox Python runtime. Follow `validation_request_id` with the existing request and job status tools for details.
4. Once the workflow reports `validated`, call `propose` to request the source write. The existing project write grant or local review applies. UDB checks the tested snapshot and original file hash again before applying the edit and retains the existing backup. Poll `status` until `applied` or `write_failed`.

Validation leaves the host source untouched. Empty or all-skipped suites cannot pass. `cancel` stops the owned inference client and reports `cancelled` when the Jobs manager confirms the client stopped. If inference already finished, UDB reads its result. PolyStrata server-side cancellation is still unverified. Use the local manager for submitted Sandbox and write requests.

Project workflow receipts are stored in the private Windows agent database under the current computer grant. After restart, use the same `request_id` with `status` to recover a reviewed diff, validation, or write request. Inference interrupted before its result was captured is reported as `inference_interrupted`; an uncertain submission stays visible for inspection. UDB does not resubmit an uncertain operation. The 32-workflow limit applies to active workflows per grant. When starting work, the bridge compacts older completed records, keeping details for up to 32 recent terminal workflows for at most 24 hours and retaining duplicate-request receipts for 48 hours.

An installed Windows/connector smoke test is required to verify the live flow.

### OpenCode

OpenCode can drive the same workflow as a remote MCP client. Add the device MCP URL returned by `udb mcp-config` to the OpenCode project and check the connection. Use an authorized UDB endpoint and the authentication flow configured for it. See [OpenCode MCP setup](https://opencode.ai/docs/mcp-servers/).

```sh
opencode mcp add udb --url "$UDB_MCP_URL"
opencode mcp list
```

Provide the registered project ID, relative Python path and task to OpenCode. Instruct it to use the `local_ai_project` tool for generation, validation and the write proposal. Qwen4 inference runs inside UDB on the enrolled Windows device. The workflow retains UDB's per-action owner grants, Sandbox isolation and source-write checks when invoked by OpenCode.
