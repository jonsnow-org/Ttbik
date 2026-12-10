import sys, os, threading
sys.path.insert(0, "/workspace/work/Ttbik/ai-system/modelscope-sham")
sys.path.insert(0, "/workspace/work/Ttbik/ai-system/colab/sham_small")
import app as A
A.STATE.update(phase="ready", media_root="/workspace/work/e2e/media")
A.build_ui().queue().launch(server_name="127.0.0.1", server_port=int(os.environ.get("PORT", 7871)))
