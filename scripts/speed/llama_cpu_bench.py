"""Speed round 2026-12-16: how fast does a Qwen3-4B Q4_0 body (the same shape as Sham Pro's sham_body.q4_0.gguf) read a prompt and write tokens
with a given llama-cpp-python build? Prints one line per thread count. Random token ids: speed does not depend on the values."""
import os, sys, time, random

import llama_cpp
from llama_cpp import Llama

path, label = sys.argv[1], sys.argv[2]
print(f"[{label}] llama_cpp {llama_cpp.__version__} system_info: {llama_cpp.llama_print_system_info().decode()[:400]}", flush=True)
random.seed(0)
prompt = [random.randint(1000, 100000) for _ in range(512)]
for t in [int(x) for x in os.environ.get("THREADS", "2,4").split(",")]:
    for tb in sorted({t, os.cpu_count() or 4}):
        llm = Llama(model_path=path, n_ctx=2048, n_threads=t, n_threads_batch=tb, n_batch=2048, n_ubatch=1024, flash_attn=True, verbose=False)
        llm.reset(); llm.eval(prompt[:16])                     # warm-up
        llm.reset(); t0 = time.time(); llm.eval(prompt); pre = time.time() - t0
        t0 = time.time()
        for i in range(24):
            llm.eval([prompt[i]])
        dec = (time.time() - t0) / 24
        print(f"[{label}] threads={t} batch_threads={tb}: prefill 512 tok {pre:.1f}s ({512/pre:.1f} tok/s), decode {dec:.3f}s/token ({1/dec:.1f} tok/s)", flush=True)
        del llm
