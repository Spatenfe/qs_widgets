"""One-off Claude calls that aren't the user's question (notes polishing, live bullets, why a job
failed): a plain `claude -p` run with no tools, the prompt on stdin, text out. They never touch
the question/answer flow in ask.py, so they don't interrupt what the user is listening to."""
import subprocess


def run_claude(prompt, model="sonnet", timeout=300):
    """Claude's text answer to `prompt`. RuntimeError if the CLI fails or times out."""
    argv = ["claude", "-p", "--setting-sources", "", "--tools", "", "--no-session-persistence",
            "--output-format", "text", "--model", model]
    try:
        p = subprocess.run(argv, input=prompt, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"claude: {e}") from e
    if p.returncode != 0 or not p.stdout.strip():
        raise RuntimeError(f"claude exit {p.returncode}: {(p.stderr or p.stdout).strip()[-300:]}")
    return p.stdout.strip()


def stream_result(out):
    """The answer in stream-json output: the `result` of the final result line, else the text
    blocks of the assistant messages. RuntimeError for an error result or no answer."""
    import json
    texts = []
    for line in out.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "result":
            if ev.get("is_error"):
                raise RuntimeError(f"claude: {str(ev.get('result'))[-300:]}")
            if (ev.get("result") or "").strip():
                return ev["result"].strip()
        elif ev.get("type") == "assistant":
            texts += [b.get("text", "") for b in (ev.get("message") or {}).get("content") or []
                      if isinstance(b, dict) and b.get("type") == "text"]
    if "".join(texts).strip():
        return "".join(texts).strip()
    raise RuntimeError("claude: no answer")


def run_claude_images(prompt, images, model="haiku", timeout=120):
    """Like run_claude, with JPEG images (base64 strings) shown before the prompt. The one user
    message goes in as stream-json on stdin (the CLI wants stream-json out then, too)."""
    import json
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}}
               for b in images] + [{"type": "text", "text": prompt}]
    msg = json.dumps({"type": "user", "message": {"role": "user", "content": content}})
    argv = ["claude", "-p", "--setting-sources", "", "--tools", "", "--no-session-persistence",
            "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--model", model]
    try:
        p = subprocess.run(argv, input=msg + "\n", capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"claude: {e}") from e
    if p.returncode != 0:
        raise RuntimeError(f"claude exit {p.returncode}: {(p.stderr or p.stdout).strip()[-300:]}")
    return stream_result(p.stdout)
