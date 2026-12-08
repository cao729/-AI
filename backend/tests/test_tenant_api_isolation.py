import unittest
from io import BytesIO
from uuid import uuid4

from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.api import app
from app.db import run, tx
from app.passwords import hasher


class TenantApiIsolationTests(unittest.TestCase):
    def setUp(self):
        self.tenant_a, self.tenant_b = str(uuid4()), str(uuid4())
        self.user_a, self.user_b = str(uuid4()), str(uuid4())
        self.admin_id, self.initial_user_id = str(uuid4()), str(uuid4())
        self.review_a, self.export_a = str(uuid4()), str(uuid4())
        self.created_review = None
        self.email_a = f"p0-{uuid4().hex}@example.com"
        self.email_b = f"p0-{uuid4().hex}@example.com"
        self.admin_email = f"p0-admin-{uuid4().hex}@example.com"
        self.initial_email = f"p0-initial-{uuid4().hex}@example.com"
        self.password = "P0-Acceptance-Password-2026"
        encoded = hasher.hash(self.password)
        initial_encoded = hasher.hash("123456")
        with tx(platform=True) as db:
            for tenant, label in ((self.tenant_a, "P0 acceptance A"), (self.tenant_b, "P0 acceptance B")):
                run(db, "INSERT INTO tenants(id,name) VALUES (:id,:name)", id=tenant, name=label)
            for user, tenant, email in ((self.user_a, self.tenant_a, self.email_a),
                                        (self.user_b, self.tenant_b, self.email_b),
                                        (self.initial_user_id, self.tenant_b, self.initial_email)):
                run(db, """INSERT INTO users(id,tenant_id,email,password,role,tenant_admin)
                           VALUES (:id,:tenant,:email,:password,'LAW_FIRM_LAWYER',true)""",
                    id=user, tenant=tenant, email=email,
                    password=initial_encoded if user == self.initial_user_id else encoded)
            run(db, "UPDATE users SET must_change_password=true WHERE id=:id", id=self.initial_user_id)
            run(db, """INSERT INTO users(id,email,password,role)
                       VALUES (:id,:email,:password,'PLATFORM_ADMIN')""",
                id=self.admin_id, email=self.admin_email, password=encoded)
        with tx(self.tenant_a) as db:
            run(db, """INSERT INTO reviews(id,tenant_id,owner,title,category,goal,counterparty,background,scope)
                       VALUES (:id,:tenant,:owner,'P0 isolation fixture','nda','','','','文档全文')""",
                id=self.review_a, tenant=self.tenant_a, owner=self.user_a)
            run(db, """INSERT INTO exports(id,tenant_id,review_id,format,state)
                       VALUES (:id,:tenant,:review,'pdf','ready')""",
                id=self.export_a, tenant=self.tenant_a, review=self.review_a)
        self.client_a = TestClient(app)
        self.client_b = TestClient(app)
        self.client_admin = TestClient(app)
        self.client_initial = TestClient(app)
        self.assertEqual(self.client_a.post("/api/v1/auth/login",
                         json={"email": self.email_a, "password": self.password}).status_code, 200)
        self.assertEqual(self.client_b.post("/api/v1/auth/login",
                         json={"email": self.email_b, "password": self.password}).status_code, 200)
        self.assertEqual(self.client_admin.post("/api/v1/auth/login",
                         json={"email": self.admin_email, "password": self.password}).status_code, 200)

    def tearDown(self):
        with tx(self.tenant_a) as db:
            run(db, "DELETE FROM exports WHERE id=:id", id=self.export_a)
            if self.created_review:
                run(db, "DELETE FROM reviews WHERE id=:id", id=self.created_review)
            run(db, "DELETE FROM reviews WHERE id=:id", id=self.review_a)
        with tx(platform=True) as db:
            run(db, "DELETE FROM audit WHERE actor IN (:a,:b,:c,:d)",
                a=self.user_a, b=self.user_b, c=self.admin_id, d=self.initial_user_id)
            run(db, "DELETE FROM auth_links WHERE email IN (:a,:b)", a=self.email_b, b=self.initial_email)
            run(db, "DELETE FROM sessions WHERE user_id IN (:a,:b,:c,:d)",
                a=self.user_a, b=self.user_b, c=self.admin_id, d=self.initial_user_id)
            run(db, "DELETE FROM users WHERE id IN (:a,:b,:c,:d)",
                a=self.user_a, b=self.user_b, c=self.admin_id, d=self.initial_user_id)
            run(db, "DELETE FROM tenants WHERE id IN (:a,:b)", a=self.tenant_a, b=self.tenant_b)
        self.client_a.close()
        self.client_b.close()
        self.client_admin.close()
        self.client_initial.close()

    def test_owner_can_view_own_review_but_other_tenant_cannot(self):
        self.assertEqual(self.client_a.get(f"/api/v1/reviews/{self.review_a}").status_code, 200)
        self.assertEqual(self.client_b.get(f"/api/v1/reviews/{self.review_a}").status_code, 404)
        self.assertEqual(self.client_b.get("/api/v1/reviews").json(), [])

    def test_other_tenant_cannot_download_original_or_report(self):
        self.assertEqual(self.client_b.get(f"/api/v1/reviews/{self.review_a}/original").status_code, 404)
        self.assertEqual(self.client_b.get(f"/api/v1/exports/{self.export_a}").status_code, 404)

    def test_other_tenant_cannot_delete_workspace(self):
        self.assertEqual(self.client_b.delete(f"/api/v1/workspaces/{self.review_a}").status_code, 404)
        self.assertEqual(self.client_a.get(f"/api/v1/reviews/{self.review_a}").status_code, 200)

    def test_workspace_list_filters_by_creator_and_date(self):
        own = self.client_a.get("/api/v1/reviews", params={"created_by": self.email_a})
        other = self.client_a.get("/api/v1/reviews", params={"created_by": self.email_b})
        future = self.client_a.get("/api/v1/reviews", params={"created_from": "2099-01-01"})
        invalid = self.client_a.get("/api/v1/reviews", params={
            "created_from": "2026-12-09", "created_to": "2026-12-08"
        })
        self.assertEqual([item["id"] for item in own.json()], [self.review_a])
        self.assertEqual(other.json(), [])
        self.assertEqual(future.json(), [])
        self.assertEqual(invalid.status_code, 422)

    def test_initial_password_must_be_changed_and_old_password_stops_working(self):
        self.assertEqual(self.client_initial.post("/api/v1/auth/login",
                         json={"email": self.initial_email, "password": "123456"}).status_code, 200)
        self.assertTrue(self.client_initial.get("/api/v1/auth/me").json()["must_change_password"])
        self.assertEqual(self.client_initial.get("/api/v1/reviews").status_code, 403)
        self.assertEqual(self.client_initial.post("/api/v1/auth/change-initial-password",
                         json={"password": "NewPass6"}).status_code, 200)
        self.assertEqual(self.client_initial.post("/api/v1/auth/login",
                         json={"email": self.initial_email, "password": "123456"}).status_code, 401)
        self.assertEqual(self.client_initial.post("/api/v1/auth/login",
                         json={"email": self.initial_email, "password": "NewPass6"}).status_code, 200)

    def test_password_reset_link_is_single_use(self):
        issued = self.client_admin.post(f"/api/v1/admin/users/{self.user_b}/password-reset-link")
        self.assertEqual(issued.status_code, 200)
        token = issued.json()["link"].split("#reset/", 1)[1]
        payload = {"token": token, "password": "ResetPass6"}
        self.assertEqual(self.client_a.post("/api/v1/auth/accept-password-reset", json=payload).status_code, 200)
        self.assertEqual(self.client_a.post("/api/v1/auth/accept-password-reset", json=payload).status_code, 400)
        self.assertEqual(self.client_b.get("/api/v1/auth/me").status_code, 401)
        self.assertEqual(self.client_b.post("/api/v1/auth/login",
                         json={"email": self.email_b, "password": "ResetPass6"}).status_code, 200)

    def test_paste_text_is_accepted_and_scanned_pdf_is_rejected(self):
        accepted = self.client_a.post("/api/v1/reviews", data={
            "title": "P0 pasted text fixture", "category": "nda", "source": "保密信息范围应明确列出。",
            "goal": "", "counterparty": "", "background": ""
        })
        self.assertEqual(accepted.status_code, 201)
        self.created_review = accepted.json()["id"]

        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        scanned = BytesIO()
        writer.write(scanned)
        rejected = self.client_a.post("/api/v1/reviews", data={
            "title": "P0 scan rejection fixture", "category": "nda", "source": "",
            "goal": "", "counterparty": "", "background": ""
        }, files={"upload": ("scan.pdf", scanned.getvalue(), "application/pdf")})
        self.assertEqual(rejected.status_code, 422)
        self.assertIn("文本层", rejected.json()["detail"])


if __name__ == "__main__":
    unittest.main()
