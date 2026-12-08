import unittest

from app.db import one, run, tx, uid


class TenantOperationsRlsTests(unittest.TestCase):
    def test_jobs_usage_and_audit_are_tenant_scoped(self):
        tenant_a, tenant_b = uid(), uid()
        user_a, user_b = uid(), uid()
        audit_a, audit_b = uid(), uid()
        job_a, job_b = uid(), uid()
        usage_a, usage_b = uid(), uid()
        try:
            with tx(platform=True) as db:
                run(db, "INSERT INTO tenants(id,name) VALUES (:id,:name)", id=tenant_a, name="RLS test A")
                run(db, "INSERT INTO tenants(id,name) VALUES (:id,:name)", id=tenant_b, name="RLS test B")
                for user_id, tenant in ((user_a, tenant_a), (user_b, tenant_b)):
                    run(db, """INSERT INTO users(id,tenant_id,email,password,role)
                               VALUES (:id,:tenant,:email,'test','LAW_FIRM_LAWYER')""",
                        id=user_id, tenant=tenant, email=f"rls-{user_id}@example.com")
                for tenant, audit_id, job_id, usage_id in (
                    (tenant_a, audit_a, job_a, usage_a), (tenant_b, audit_b, job_b, usage_b),
                ):
                    run(db, "INSERT INTO audit(tenant_id,action,target) VALUES (:tenant,'rls_test',:target)",
                        tenant=tenant, target=audit_id)
                    run(db, "INSERT INTO jobs(id,tenant_id,target,kind) VALUES (:id,:tenant,:target,'rls_test')",
                        id=job_id, tenant=tenant, target=job_id)
                    run(db, """INSERT INTO usage(id,tenant_id,target,period,kind,units)
                               VALUES (:id,:tenant,:target,'2099-01','rls_test',1)""",
                        id=usage_id, tenant=tenant, target=usage_id)

            for tenant, user_id, other_user, audit_id, job_id, usage_id, other_audit, other_job, other_usage in (
                (tenant_a, user_a, user_b, audit_a, job_a, usage_a, audit_b, job_b, usage_b),
                (tenant_b, user_b, user_a, audit_b, job_b, usage_b, audit_a, job_a, usage_a),
            ):
                with tx(tenant) as db:
                    self.assertEqual(one(db, "SELECT count(*) n FROM users WHERE id=:id", id=user_id)["n"], 1)
                    self.assertEqual(one(db, "SELECT count(*) n FROM users WHERE id=:id", id=other_user)["n"], 0)
                    self.assertEqual(one(db, "SELECT count(*) n FROM audit WHERE target=:id", id=audit_id)["n"], 1)
                    self.assertEqual(one(db, "SELECT count(*) n FROM jobs WHERE id=:id", id=job_id)["n"], 1)
                    self.assertEqual(one(db, "SELECT count(*) n FROM usage WHERE id=:id", id=usage_id)["n"], 1)
                    self.assertEqual(one(db, "SELECT count(*) n FROM audit WHERE target=:id", id=other_audit)["n"], 0)
                    self.assertEqual(one(db, "SELECT count(*) n FROM jobs WHERE id=:id", id=other_job)["n"], 0)
                    self.assertEqual(one(db, "SELECT count(*) n FROM usage WHERE id=:id", id=other_usage)["n"], 0)

            with tx() as db:
                self.assertEqual(one(db, "SELECT count(*) n FROM users WHERE id IN (:a,:b)",
                                     a=user_a, b=user_b)["n"], 0)
                self.assertEqual(one(db, "SELECT count(*) n FROM audit WHERE action='rls_test'")["n"], 0)
                self.assertEqual(one(db, "SELECT count(*) n FROM jobs WHERE kind='rls_test'")["n"], 0)
                self.assertEqual(one(db, "SELECT count(*) n FROM usage WHERE kind='rls_test'")["n"], 0)

            with tx(platform=True) as db:
                self.assertEqual(one(db, "SELECT count(*) n FROM users WHERE id IN (:a,:b)",
                                     a=user_a, b=user_b)["n"], 2)
                self.assertEqual(one(db, "SELECT count(*) n FROM audit WHERE action='rls_test'")["n"], 2)
                self.assertEqual(one(db, "SELECT count(*) n FROM jobs WHERE kind='rls_test'")["n"], 2)
                self.assertEqual(one(db, "SELECT count(*) n FROM usage WHERE kind='rls_test'")["n"], 2)
        finally:
            with tx(platform=True) as db:
                run(db, "DELETE FROM users WHERE id IN (:a,:b)", a=user_a, b=user_b)
                run(db, "DELETE FROM usage WHERE id IN (:a,:b)", a=usage_a, b=usage_b)
                run(db, "DELETE FROM jobs WHERE id IN (:a,:b)", a=job_a, b=job_b)
                run(db, "DELETE FROM audit WHERE action='rls_test' AND target IN (:a,:b)", a=audit_a, b=audit_b)
                run(db, "DELETE FROM tenants WHERE id IN (:a,:b)", a=tenant_a, b=tenant_b)


if __name__ == "__main__":
    unittest.main()
