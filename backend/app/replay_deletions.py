"""Replay deletion markers against a restored database before serving requests."""
from . import files
from .db import one, run, tx
from .worker import delete_job


def main():
    count = 0
    for tenant, target in sorted(files.deletion_markers()):
        with tx(tenant) as db:
            row = one(db, """UPDATE reviews SET state='deleting' WHERE id=:id
                             AND state<>'deleted' RETURNING id""", id=target)
            if not row:
                continue
            run(db, "UPDATE usage SET reserved=0 WHERE id=:id AND units=0", id=target)
            run(db, "UPDATE usage SET reserved=0 WHERE target=:target AND kind='parse' AND units=0",
                target=target)
        delete_job({"tenant_id": tenant, "target": target})
        count += 1
    print(f"Deletion markers applied: {count}")


if __name__ == "__main__":
    main()

