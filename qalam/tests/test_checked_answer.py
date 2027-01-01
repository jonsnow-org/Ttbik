from qalam.agent import broken_python


def test_only_unreadable_python_is_rejected():
    assert broken_python("```python\ndef f(:\n```")
    assert not broken_python("```python\n    x = 1\n    y = x\n```")
    assert not broken_python("no code here") and not broken_python("```js\nf(\n```")
