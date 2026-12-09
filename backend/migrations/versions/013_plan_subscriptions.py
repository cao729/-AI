from alembic import op


revision = "013_plan_subscriptions"
down_revision = "012_tenant_closure_request"


def upgrade():
    op.execute("""CREATE TABLE subscription_plans (
        id text PRIMARY KEY,
        name text NOT NULL,
        version integer NOT NULL DEFAULT 1 CHECK(version>0),
        fee integer NOT NULL CHECK(fee>=0),
        review_limit integer NOT NULL CHECK(review_limit>=0 AND review_limit<=1000),
        page_limit integer NOT NULL CHECK(page_limit>=0 AND page_limit<=2400),
        active boolean NOT NULL DEFAULT true,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(name,version)
    )""")
    op.execute("""CREATE TABLE tenant_subscriptions (
        id text PRIMARY KEY,
        tenant_id text NOT NULL REFERENCES tenants,
        plan_id text NOT NULL REFERENCES subscription_plans,
        plan_name text NOT NULL,
        plan_version integer NOT NULL,
        fee integer NOT NULL,
        review_limit integer NOT NULL,
        page_limit integer NOT NULL,
        status text NOT NULL CHECK(status IN ('active','ended','expired')),
        period_start date NOT NULL,
        period_end date,
        created_by text REFERENCES users,
        created_at timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute("CREATE UNIQUE INDEX tenant_one_active_subscription ON tenant_subscriptions(tenant_id) WHERE status='active'")
    op.execute("ALTER TABLE subscription_plans ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenant_subscriptions ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY subscription_plans_admin_scope ON subscription_plans
        USING (current_setting('app.platform', true) = 'true')
        WITH CHECK (current_setting('app.platform', true) = 'true')""")
    op.execute("""CREATE POLICY tenant_subscriptions_scope ON tenant_subscriptions
        USING (tenant_id = NULLIF(current_setting('app.tenant', true), '')
               OR current_setting('app.platform', true) = 'true')
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant', true), '')
                    OR current_setting('app.platform', true) = 'true')""")
    op.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON subscription_plans,tenant_subscriptions TO agentlaw")
    op.execute("""INSERT INTO subscription_plans(id,name,version,fee,review_limit,page_limit)
                   VALUES ('pilot-v1','试点套餐',1,500,50,400)
                   ON CONFLICT(name,version) DO NOTHING""")


def downgrade():
    op.execute("DROP TABLE IF EXISTS tenant_subscriptions")
    op.execute("DROP TABLE IF EXISTS subscription_plans")
