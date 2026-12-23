"""Vue 表单的静态安全和可访问性约束；重渲染另用真实浏览器验证。"""
from pathlib import Path

import pytest

VIEWS = Path(__file__).resolve().parents[1] / "shilie/src/views"


@pytest.mark.parametrize("view,expr", [
    ("LoginView.vue", "error || auth.statusError"),
    ("module/items/CoCreateView.vue", "cur.error"),
    ("module/items/CoCreateView.vue", "vault.error"),
])
def test_alert_uses_escaped_conditional_text(view, expr):
    source = (VIEWS / view).read_text(encoding="utf-8")
    alert = next(line for line in source.splitlines()
                 if 'role="alert"' in line and 'v-if="' + expr + '"' in line)
    assert "{{ " + expr + " }}" in alert
    assert "v-html" not in alert
    if view == "LoginView.vue":
        form = source.split("<form ", 1)[1].split("</form>", 1)[0]
        assert form.count('role="alert"') == 1
        assert form.index(alert) < form.index('type="submit"')
        assert 'error.value = ""' in source
