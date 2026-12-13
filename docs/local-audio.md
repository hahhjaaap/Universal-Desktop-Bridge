# Local Stable Audio API

> **0.17 source reference.** Verify the installed build, actual tool schemas, permissions and deployed services independently. [current source and release status](current-version.md).

UDB exposes Stable Audio 3 Medium as the owner-gated local_audio tool. The
ComfyUI process is started by the Windows owner, outside UDB's 4 GiB job limit.
The bridge connects only to 127.0.0.1:8190; do not expose the ComfyUI port to
the LAN or Internet. Install the runtime and models separately.

Required ComfyUI model names:
- checkpoints/stable_audio_3_medium.safetensors
- text_encoders/t5gemma_b_b_ul2.safetensors

Start ComfyUI from its directory, using its own Python environment:

    python main.py --listen 127.0.0.1 --port 8190 --lowvram --disable-dynamic-vram --use-pytorch-cross-attention --force-fp16 --disable-auto-launch

Use --extra-model-paths-config if the models are in another directory.
Keep PolyStrata (127.0.0.1:8097) running but unload Qwen4 first. The bridge
requires explicit evidence that Qwen4 is unloaded and has zero in-flight
requests before audio submission. Do not independently reload Qwen while
audio generation is active. GPU coordination with other local applications is
not atomic.

Example tool inputs (include the selected device_id in Fleet mode):

    {"action":"status"}
    {"action":"generate","request_id":"shield-001","prompt":"Futuristic energy shield activation, isolated SFX, no music or speech","seconds":5,"steps":8,"seed":1234}
    {"action":"read","job_id":"<job_id returned by generate>"}

The native tool uses a fixed graph, 1-30 seconds, 1-16 LCM sampling steps,
one item per request, and FLAC output. Files are under ComfyUI/output/audio/udb.
The output paths in a successful result are relative to ComfyUI/output; use
existing authorized file tools to access files. No arbitrary paths, shell,
external URL or caller-supplied graph are accepted.

Receipts are scoped to the current local owner grant and worker lifetime.
Use list to recover the job ID after a lost reply, then read to check the
queue or history. Recovery needs a ComfyUI version that honors a client
prompt ID and keeps the corresponding queue or history entry. An unseen
job stays uncertain. An explicit graph validation rejection allows retry
with the same request ID. Do not replay an unknown submission after restart.
A pending owned job can be removed from the queue, but
cancellation is not guaranteed because queue removal races execution.
Running jobs are not interrupted. Use unload when the queue is idle to
request GPU memory release; check memory independently before loading Qwen.
The tool does not stop ComfyUI or change machine configuration.

The same Windows owner grant and explicit relay tool/action scope used by
local_ai apply. The new tool is not automatically included in legacy
explicit grants. Upgrade the Windows agent and matching Fleet relay before
refreshing tool discovery. No model weights are included in UDB.
