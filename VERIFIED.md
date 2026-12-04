# Verification

Local baseline: Rust 1.94.0, Cot 0.8.0, Python 3.12, Django 5.2.11 and SQLite.
All test databases and data are disposable.

| Check | Evidence |
| --- | --- |
| Schema CLI | Both fixture schemas applied to SQLite. Valid records accepted; duplicate pairs, orphan foreign keys, invalid Boolean and missing non-null fields rejected; workshop parent deletion set its link to NULL. Fifteen malformed or unsupported inputs refused without output SQL. |
| Cot startup | The real app created the quiz schema, accepted three distinct pairs and rejected both orphans and the duplicate. Rows and constraints survived restart. Deleting an attempt cascaded only to its answers. |
| Cot admin HTTP | Guests redirected to sign-in; a mixed-script student persisted after restart; deleting the class removed its student. |
| Django oracle | Real Django schema matched the serialized metadata for both fixture families. Verified source-side duplicate rejection and quiz foreign-key errors. |

Neither a live Django application migration nor production deployment was tested.
