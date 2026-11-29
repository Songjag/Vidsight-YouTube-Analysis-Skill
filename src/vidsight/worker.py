"""Internal worker entry point. Use the vidsight CLI or MCP tools instead."""
from .core.supervisor import worker_main

if __name__ == "__main__":
    worker_main()
