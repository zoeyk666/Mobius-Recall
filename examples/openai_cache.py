"""Inspect two synthetic requests locally. Run python3 -B examples/openai_cache.py."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def generate_with(client):
    """Optional text-only callback for examples.backend.handle(openai=...)."""
    def generate(body, action, readback):
        if body is None or action == 'isolated':
            raise ValueError('请在原应用中本地处理本次请求')
        response = client.responses.create(**body)
        if response.status != 'completed' or not response.output_text.strip():
            raise RuntimeError('本轮没有完整的文字回复')
        usage = response.usage.model_dump(exclude_none=True) if response.usage else {}
        return response.output_text, usage, []
    return generate


def demo():
    from mobius.engine import Engine
    from mobius.recall import Recall
    with TemporaryDirectory() as folder:
        app = Engine(Path(folder)/'example.db', Recall({}))
        app.create_space('demo', '演示')
        app.edit_note('demo', dict(kind='rule', title='风格', body='说得简短些。'))
        app.edit_note('demo', dict(title='相机', body='蓝色相机放在书架上。'))
        for i, question in enumerate(['相机放在哪里？', '它是什么颜色？']):
            turn = app.recall('demo', dict(request_id='sample-'+str(i), agent_id='api',
                              query=question, mode='force', openai={'model':'gpt-5.6-sol'}))
            body = turn['openai_request']
            print('第', i+1, '轮')
            for item in body['input']:
                content = item['content']
                if isinstance(content, str):
                    print(' ', item['role'], '·', content)
                else:
                    block = content[0]
                    mark = block.get('prompt_cache_breakpoint', {})
                    print(' ', item['role'], mark.get('ttl','·'), block['text'][:36])
            app.commit('demo', dict(receipt_id=turn['receipt_id'], status='delivered',
                                   answer=['在书架上。','蓝色。'][i]))


if __name__ == '__main__':
    demo()
