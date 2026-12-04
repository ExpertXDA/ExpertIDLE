"""Isolated entry point. No imports from the edited project's directory."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from expertidle.workbench import search_text, format_source

def main():
    try:
        request = json.loads(sys.stdin.read())
        if request['action'] == 'format':
            response = format_source(request['source'], request['interpreter'], request['filename'], request.get('tool', 'auto'))
        else:
            response = search_text(request['source'], request['needle'], **request.get('options', {}))
        print(json.dumps(response, ensure_ascii=True))
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=True))

if __name__ == '__main__':
    main()
