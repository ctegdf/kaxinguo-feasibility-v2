"""Connect an R25 planner request to its registered model service."""

from http.client import HTTPException
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from runtime.handoff.tools.r21.parent_r20.frozen.transport import read, wire


MODEL_CONFIG = Path(__file__).resolve().parent / 'runtime/handoff/tools/r21/parent_r20/model_config.json'


class LiveModelError(RuntimeError):
    def __init__(self, message, original_response=None):
        super().__init__(message)
        self.original_response = original_response


def _response_body(raw):
    text = raw.decode('utf-8', errors='replace')
    try:
        envelope = json.loads(text)
    except ValueError:
        return text
    return envelope if isinstance(envelope, dict) else text


class LiveModel:
    def __init__(self, model='qwen36', endpoint=None):
        configs = read(MODEL_CONFIG)
        if model not in configs:
            raise ValueError('模型须为 qwen36 或 qwen35')
        self.model = model
        self.model_id = configs[model]['model']
        self.endpoint = (endpoint or os.environ.get(f'R25_ENDPOINT_{model.upper()}')
                         or configs[model]['endpoint']).rstrip('/')
        parts = urlsplit(self.endpoint)
        if (parts.scheme not in {'http', 'https'} or not parts.hostname
                or parts.username is not None or parts.query or parts.fragment):
            raise ValueError('模型服务地址须为 HTTP(S) URL，且不含凭据、查询参数或片段')
        if not self.endpoint.endswith('/chat/completions'):
            if not self.endpoint.endswith('/v1'):
                self.endpoint += '/v1'
            self.endpoint += '/chat/completions'
        self._opener = build_opener(ProxyHandler({}))

    def request(self, request):
        """Return the decision object and original response envelope for recording."""
        if request.get('model') != self.model_id:
            raise LiveModelError(f'规划请求的模型应为 {self.model_id}')
        http_request = Request(self.endpoint, data=wire(request),
                               headers={'Content-Type': 'application/json'}, method='POST')
        try:
            with self._opener.open(http_request, timeout=180) as response:
                original = _response_body(response.read())
        except HTTPError as error:
            with error:
                original = _response_body(error.read())
            raise LiveModelError(f'模型服务返回 HTTP {error.code}', original) from None
        except (OSError, HTTPException) as error:
            raise LiveModelError(f'模型服务连接失败（{error}）') from None

        if not isinstance(original, dict):
            raise LiveModelError('模型服务回包应为 JSON 对象', original)
        if original.get('model') != self.model_id or original.get('mock_notice'):
            raise LiveModelError(f'模型服务回包的模型应为 {self.model_id}', original)
        choices = original.get('choices')
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
            raise LiveModelError('模型服务回包应包含一条决定', original)
        choice = choices[0]
        if choice.get('finish_reason') == 'length':
            raise LiveModelError('模型输出达到词元上限，决定未接收', original)
        try:
            message = choice['message']
            if message['role'] != 'assistant' or choice.get('finish_reason') != 'stop':
                raise ValueError
            output = json.loads(message['content'])
        except (KeyError, TypeError, ValueError):
            raise LiveModelError('模型回包缺少完整的 JSON 决定', original) from None
        if not isinstance(output, dict):
            raise LiveModelError('模型决定应为 JSON 对象', original)
        return output, original
