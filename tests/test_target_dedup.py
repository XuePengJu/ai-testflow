"""按被测站点归档（方案A）：create_task 同址归并 target + TaskOut 回填 target_name/target_url。

覆盖：
- 同一用户对同一 URL（含尾斜杠 / 大小写差异）反复提交 explore → 只产生一个 target；
- 不同 URL → 各自独立的 target；
- 复用已有 target 时现场传账密 → 更新其凭据（Fernet 加密落库，auth_type 置 form）；
- 响应体回填 target_name / target_url。
"""
import uuid

from app.core.db import SessionLocal
from app.models.automation import TestTarget, decrypt_credential
from app.models.user import User


def _post_task(client, token: str, **extra):
    return client.post(
        "/api/tasks",
        headers={"Authorization": f"Bearer {token}"},
        data={"kind": "explore", **extra},
    )


def _user_id(username: str) -> int:
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.username == username).first()
        assert u, f"用户 {username} 不存在"
        return u.id
    finally:
        db.close()


class TestTargetDedup:
    def test_same_url_reuses_one_target(self, client, accounts):
        """同一用户同 URL 提交两次 explore（第二次带尾斜杠）→ 只产生一个 target。"""
        token = accounts["user"]["token"]
        url = f"https://dedup-{uuid.uuid4().hex[:8]}.example.com"
        r1 = _post_task(client, token, url=url)
        r2 = _post_task(client, token, url=f"{url}/")
        assert r1.status_code == 201, r1.text
        assert r2.status_code == 201, r2.text
        tid1, tid2 = r1.json()["target_id"], r2.json()["target_id"]
        assert tid1 and tid2, "explore 任务响应必须带回 target_id"
        assert tid1 == tid2, "同址 URL 必须归并复用同一 target"

    def test_response_fills_target_name_and_url(self, client, accounts):
        """TaskOut 回填 target_name / target_url（创建分支）。"""
        token = accounts["user"]["token"]
        url = f"https://dedup-{uuid.uuid4().hex[:8]}.example.com"
        r = _post_task(client, token, url=url, name="站点归档冒烟")
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["target_url"] == url
        assert body["target_name"] == "站点归档冒烟"

    def test_different_urls_create_distinct_targets(self, client, accounts):
        """不同 URL → 两个独立 target。"""
        token = accounts["user"]["token"]
        u1 = f"https://dedup-{uuid.uuid4().hex[:8]}.example.com"
        u2 = f"https://dedup-{uuid.uuid4().hex[:8]}.example.com"
        r1 = _post_task(client, token, url=u1)
        r2 = _post_task(client, token, url=u2)
        assert r1.status_code == 201 and r2.status_code == 201
        assert r1.json()["target_id"] != r2.json()["target_id"]

    def test_host_case_and_scheme_insensitive_merge(self, client, accounts):
        """规范化比对：host 大小写差异视为同址（scheme/host 小写、去尾斜杠在 Python 内完成）。"""
        token = accounts["user"]["token"]
        host = f"dedup-{uuid.uuid4().hex[:8]}.example.com"
        r1 = _post_task(client, token, url=f"https://{host}")
        r2 = _post_task(client, token, url=f"https://{host.upper()}")
        assert r1.status_code == 201 and r2.status_code == 201
        assert r1.json()["target_id"] == r2.json()["target_id"]

    def test_reuse_updates_credentials(self, client, accounts, db_session):
        """复用已有 target 时现场传账密 → 凭据 Fernet 加密更新，auth_type 置 form。"""
        token = accounts["user"]["token"]
        url = f"https://dedup-{uuid.uuid4().hex[:8]}.example.com"
        r1 = _post_task(client, token, url=url)
        r2 = _post_task(client, token, url=url, username="bob", password="s3cret")
        assert r1.status_code == 201 and r2.status_code == 201
        assert r1.json()["target_id"] == r2.json()["target_id"]

        db_session.expire_all()
        t = db_session.get(TestTarget, r2.json()["target_id"])
        assert t is not None
        assert t.auth_type == "form"
        assert decrypt_credential(t.username_enc) == "bob"
        assert decrypt_credential(t.password_enc) == "s3cret"

    def test_user_isolation_keeps_targets_apart(self, client, accounts):
        """归并按用户隔离：另一用户同 URL 不复用他人的 target。"""
        user_token = accounts["user"]["token"]
        admin_token = accounts["admin"]["token"]
        url = f"https://dedup-{uuid.uuid4().hex[:8]}.example.com"
        r1 = _post_task(client, user_token, url=url)
        r2 = _post_task(client, admin_token, url=url)
        assert r1.status_code == 201 and r2.status_code == 201
        assert r1.json()["target_id"] != r2.json()["target_id"]
