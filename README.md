# MIT CBA VBM v8 x GigaLean Chat

Split-screen math and physics workbench and companion demo for *Verified Block Models for Cumulative Machine Intelligence* (Fulop & Gershenfeld, MIT CBA), comparing a standard stateless LLM (left pane) against the VBM v8 Lean 4.36.0 verifier plus the live [GigaLean](https://gigalean.org/) corpus (right pane). Supports **Neon** (Gemini API), **Fable 5.2** (Anthropic API), and **Astra 6.3** (OpenAI-compatible API), plus zero-key interactive Lean 4.36.0 paper sandboxes and an offline-verified Paper Results drawer (Figs. 1–5).

See [demo/vbm-chat/README.md](demo/vbm-chat/README.md) for full documentation, environment variables, and the trust-level legend, and [demo/vbm-chat/CONTRACT.md](demo/vbm-chat/CONTRACT.md) for the Lean RPC, REST, and SSE contracts.

## Quick start (Docker, Mathlib 4 baked in)

```bash
docker build -f demo/vbm-chat/Dockerfile -t vbm-chat .
docker run --rm -p 8080:8080 \
  -e GEMINI_API_KEY="$GEMINI_API_KEY" \
  -e ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  -e OPENAI_API_KEY="$OPENAI_API_KEY" \
  -v vbm_chat_data:/data \
  vbm-chat
```

For a smaller Lean 4.36.0 Core (`Init`) image without Mathlib 4, pass `--build-arg WITH_MATHLIB=0`.

## Quick start (local)

Requires Python 3.12+ and `elan` with `leanprover/lean4:v4.36.0`.

```bash
cd demo/vbm-chat
cp .env.example .env
pip install -r requirements.txt
./scripts/build_lean.sh          # or ./scripts/build_lean.sh --mathlib
uvicorn backend.app:app --host 127.0.0.1 --port 8080
```

## License

MIT. See [LICENSE](LICENSE).
