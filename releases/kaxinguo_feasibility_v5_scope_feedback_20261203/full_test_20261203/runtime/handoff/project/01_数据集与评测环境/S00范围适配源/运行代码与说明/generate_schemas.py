"""Public v5 generation entrypoint; the v4 baseline remains immutable."""
from unified_schema import generate
import json
if __name__ == '__main__':
    print(json.dumps(generate(), ensure_ascii=False))
