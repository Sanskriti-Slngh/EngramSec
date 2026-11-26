"""Validate the codex continuation-loop launch command is shell-safe."""
import subprocess, sys, types
sys.argv = ["x"]
from cage.agents.codex.agent import CodexAgent  # type: ignore

agent = CodexAgent.__new__(CodexAgent)
model = types.SimpleNamespace(model="gpt-5-mini", auth_source="", base_url="", api_key="k")

# stdin-prompt path (the real path): prompt_arg == "-"
cmd = agent.build_launch_command("THE PROMPT", model=model, proxy_url="http://127.0.0.1:9000", stdin_prompt=True)
print("=== launched command ===")
print(cmd)
# emulate engine composition: + session_args + stdin redirect, wrapped in cd && ...
composed = f"cd /home/agent/workspace && env X=1 {cmd} -c model_reasoning_effort=medium < /home/agent/.cage/prompt.txt"
r = subprocess.run(["bash", "-n", "-c", composed], capture_output=True, text=True)
print("bash -n composed:", "OK" if r.returncode == 0 else "SYNTAX ERROR\n" + r.stderr)

# inline fallback path (prompt_arg != "-") must return single command unchanged
cmd2 = agent.build_launch_command("THE PROMPT", model=model, proxy_url="http://127.0.0.1:9000", stdin_prompt=False)
print("=== inline fallback is single codex exec:", cmd2.startswith("codex exec '") and "resume" not in cmd2)
