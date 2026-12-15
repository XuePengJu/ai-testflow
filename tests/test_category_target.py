"""分类树并入站点节点（方案 A+C）：Category.target_id / is_auto + 页面自动派生。

覆盖：
- 创建分类带 target_id → list 返回 target_id/is_auto；
- target_id 非本人 / 不存在 → 404；
- sync_page_categories：pages_json 派生 is_auto 节点（title / URL 兜底）、幂等、
  手动同名分类跳过、坏 JSON 容错、超长名截断；
- 删除 target → 其下分类 target_id 置 NULL（升级为普通分类，parent_id 不动）。
"""
import json
import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.automation import TestTarget
from app.models.category import Category
from app.models.user import User
from app.services.page_category_sync import sync_page_categories


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _create_target(client, token: str, name: str = "页面派生站点") -> str:
    r = client.post("/api/targets", headers=_headers(token), data={
        "name": name,
        "base_url": f"https://sync-{uuid.uuid4().hex[:8]}.example.com",
    })
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _user_id(username: str) -> int:
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.username == username).first()
        assert u, f"用户 {username} 不存在"
        return u.id
    finally:
        db.close()


class TestCategoryTargetField:
    """契约 1/2/3：分类带 target_id 的 CRUD 行为。"""

    def test_create_with_target_id_and_list_roundtrip(self, client, accounts):
        """创建分类带 target_id → 创建响应与 list 均回传 target_id/is_auto。"""
        token = accounts["user"]["token"]
        tid = _create_target(client, token)
        r = client.post("/api/categories", headers=_headers(token),
                        json={"name": "站点下分类", "target_id": tid})
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["target_id"] == tid
        assert body["is_auto"] is False

        r = client.get("/api/categories", headers=_headers(token))
        assert r.status_code == 200, r.text
        item = next(c for c in r.json() if c["id"] == body["id"])
        assert item["target_id"] == tid
        assert item["is_auto"] is False

    def test_create_without_target_id_defaults(self, client, accounts):
        """不传 target_id → 兼容旧语义，target_id=None / is_auto=False。"""
        token = accounts["user"]["token"]
        r = client.post("/api/categories", headers=_headers(token),
                        json={"name": f"普通分类-{uuid.uuid4().hex[:6]}"})
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["target_id"] is None
        assert body["is_auto"] is False

    def test_create_with_foreign_target_404(self, client, accounts):
        """挂别人的 target → 404（不暴露存在性）。"""
        user_token = accounts["user"]["token"]
        admin_token = accounts["admin"]["token"]
        tid = _create_target(client, admin_token)
        r = client.post("/api/categories", headers=_headers(user_token),
                        json={"name": "偷挂别人的站点", "target_id": tid})
        assert r.status_code == 404, r.text

    def test_create_with_missing_target_404(self, client, accounts):
        """target_id 不存在 → 404。"""
        token = accounts["user"]["token"]
        r = client.post("/api/categories", headers=_headers(token),
                        json={"name": "挂不存在的站点", "target_id": "nope123nope"})
        assert r.status_code == 404, r.text


class TestPageCategorySync:
    """契约 4 / 方案 C：pages_json → 站点下页面自动节点。"""

    def _make_target(self, db_session, user_id: int, pages_json: str | None) -> TestTarget:
        t = TestTarget(
            id=uuid.uuid4().hex[:12], user_id=user_id, name="sync测试",
            base_url="https://sync.example.com", pages_json=pages_json,
        )
        db_session.add(t)
        db_session.commit()
        return t

    def _auto_names(self, db_session, target_id: str) -> list[Category]:
        return db_session.execute(
            select(Category).where(
                Category.target_id == target_id, Category.parent_id.is_(None))
        ).scalars().all()

    def test_two_pages_create_two_auto_nodes(self, client, accounts, db_session):
        """两页面（一有 title 一无）→ 建 2 个 is_auto 节点；无 title 用 URL 末段。"""
        uid = _user_id("alice")
        t = self._make_target(db_session, uid, json.dumps([
            {"url": "https://x.example.com/login", "title": "登录页"},
            {"url": "https://x.example.com/a/b/report/", "title": ""},
        ], ensure_ascii=False))
        res = sync_page_categories(db_session, uid, t)
        db_session.commit()
        assert res == {"created": 2}
        cats = {c.name: c for c in self._auto_names(db_session, t.id)}
        assert set(cats) == {"登录页", "report"}
        assert all(c.is_auto is True for c in cats.values())
        assert all(c.user_id == uid and c.parent_id is None for c in cats.values())

    def test_rerun_is_idempotent(self, client, accounts, db_session):
        """重跑（pages_json 不变）→ 不重复建节点。"""
        uid = _user_id("alice")
        pages = json.dumps([{"url": "https://x.example.com/p1", "title": "页面一"}])
        t = self._make_target(db_session, uid, pages)
        assert sync_page_categories(db_session, uid, t) == {"created": 1}
        db_session.commit()
        assert sync_page_categories(db_session, uid, t) == {"created": 0}
        db_session.commit()
        assert len(self._auto_names(db_session, t.id)) == 1

    def test_manual_same_name_skipped(self, client, accounts, db_session):
        """用户手动建过同名分类（is_auto=False）→ sync 跳过，不重复建。"""
        token = accounts["user"]["token"]
        uid = _user_id("alice")
        tid = _create_target(client, token)
        r = client.post("/api/categories", headers=_headers(token),
                        json={"name": "登录页", "target_id": tid})
        assert r.status_code == 201, r.text
        manual_id = r.json()["id"]

        t = db_session.get(TestTarget, tid)
        t.pages_json = json.dumps([
            {"url": "https://x.example.com/login", "title": "登录页"},
            {"url": "https://x.example.com/orders", "title": "订单页"},
        ])
        db_session.commit()
        res = sync_page_categories(db_session, uid, t)
        db_session.commit()
        assert res == {"created": 1}  # 只补「订单页」，「登录页」被手动节点挡住

        cats = {c.name: c for c in self._auto_names(db_session, tid)}
        assert set(cats) == {"登录页", "订单页"}
        assert cats["登录页"].id == manual_id and cats["登录页"].is_auto is False

    def test_bad_or_empty_pages_json_noop(self, client, accounts, db_session):
        """pages_json 为空 / 坏 JSON → 返回 {"created": 0}，不建节点。"""
        uid = _user_id("alice")
        for raw in (None, "", "not-json{{{"):
            t = self._make_target(db_session, uid, raw)
            res = sync_page_categories(db_session, uid, t)
            db_session.commit()
            assert res == {"created": 0}, f"pages_json={raw!r} 应跳过"
            assert self._auto_names(db_session, t.id) == []

    def test_long_title_truncated_to_64(self, client, accounts, db_session):
        """超长 title 截断到 64 字符。"""
        uid = _user_id("alice")
        long_title = "超" * 100
        t = self._make_target(db_session, uid, json.dumps(
            [{"url": "https://x.example.com/p", "title": long_title}]))
        res = sync_page_categories(db_session, uid, t)
        db_session.commit()
        assert res == {"created": 1}
        cat = self._auto_names(db_session, t.id)[0]
        assert cat.name == "超" * 64

    def test_duplicate_page_names_one_node(self, client, accounts, db_session):
        """同 target 下重名页面只建一个节点。"""
        uid = _user_id("alice")
        t = self._make_target(db_session, uid, json.dumps([
            {"url": "https://x.example.com/a", "title": "同名页"},
            {"url": "https://x.example.com/b", "title": "同名页"},
        ]))
        res = sync_page_categories(db_session, uid, t)
        db_session.commit()
        assert res == {"created": 1}


class TestTargetDeleteFallback:
    """契约兜底：删除 target → 名下分类 target_id 置 NULL，层级不动。"""

    def test_delete_target_nulls_category_target_id(self, client, accounts):
        """删 target 后分类升级为普通分类：target_id=None、parent_id 保留。"""
        token = accounts["user"]["token"]
        tid = _create_target(client, token)

        r = client.post("/api/categories", headers=_headers(token),
                        json={"name": "顶级分类"})
        assert r.status_code == 201, r.text
        parent_id = r.json()["id"]
        r = client.post("/api/categories", headers=_headers(token),
                        json={"name": "站点子分类", "parent_id": parent_id,
                              "target_id": tid})
        assert r.status_code == 201, r.text
        child_id = r.json()["id"]

        r = client.delete(f"/api/targets/{tid}", headers=_headers(token))
        assert r.status_code == 200, r.text

        r = client.get("/api/categories", headers=_headers(token))
        assert r.status_code == 200, r.text
        items = {c["id"]: c for c in r.json()}
        child = items[child_id]
        assert child["target_id"] is None, "删 target 后 target_id 必须置 NULL"
        assert child["parent_id"] == parent_id, "parent_id 层级必须保留"

    def test_delete_target_keeps_other_categories(self, client, accounts):
        """无关分类不受影响。"""
        token = accounts["user"]["token"]
        tid = _create_target(client, token)
        r = client.post("/api/categories", headers=_headers(token),
                        json={"name": f"无关分类-{uuid.uuid4().hex[:6]}"})
        assert r.status_code == 201, r.text
        other_id = r.json()["id"]

        r = client.delete(f"/api/targets/{tid}", headers=_headers(token))
        assert r.status_code == 200, r.text
        r = client.get("/api/categories", headers=_headers(token))
        other = next(c for c in r.json() if c["id"] == other_id)
        assert other["target_id"] is None and other["name"].startswith("无关分类")


class TestTargetPatch:
    """V5.14：PATCH /api/targets/{id} 重命名 / 改址（权限同 GET/DELETE）。"""

    def test_patch_rename_and_url(self, client, accounts):
        token = accounts["user"]["token"]
        tid = _create_target(client, token)
        r = client.patch(f"/api/targets/{tid}", headers=_headers(token),
                         json={"name": "  自定义站点名  "})
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "自定义站点名"
        r = client.patch(f"/api/targets/{tid}", headers=_headers(token),
                         json={"base_url": "https://new-site.example.com/path/"})
        assert r.status_code == 200, r.text
        assert r.json()["base_url"] == "https://new-site.example.com/path"

    def test_patch_validation(self, client, accounts):
        token = accounts["user"]["token"]
        tid = _create_target(client, token)
        assert client.patch(f"/api/targets/{tid}", headers=_headers(token),
                            json={"name": "   "}).status_code == 400
        assert client.patch(f"/api/targets/{tid}", headers=_headers(token),
                            json={}).status_code == 400
        assert client.patch(f"/api/targets/{tid}", headers=_headers(token),
                            json={"base_url": "ftp://example.com"}).status_code == 400
        assert client.patch(f"/api/targets/{tid}", headers=_headers(token),
                            json={"base_url": ""}).status_code == 400

    def test_patch_foreign_target_404(self, client, accounts):
        admin_token = accounts["admin"]["token"]
        user_token = accounts["user"]["token"]
        tid = _create_target(client, admin_token)
        r = client.patch(f"/api/targets/{tid}", headers=_headers(user_token),
                         json={"name": "越权改名"})
        assert r.status_code == 404
