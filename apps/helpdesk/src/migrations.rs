use cot::db::{
    Result,
    migrations::{Migration, MigrationContext, Operation, SyncDynMigration, migration_op},
};

struct Initial;
impl Migration for Initial {
    const APP_NAME: &'static str = "helpdesk";
    const MIGRATION_NAME: &'static str = "m_0001_initial";
    const DEPENDENCIES: &'static [cot::db::migrations::MigrationDependency] = &[];
    const OPERATIONS: &'static [Operation] = &[Operation::custom(initial).build()];
}

#[migration_op]
async fn initial(ctx: MigrationContext<'_>) -> Result<()> {
    let mut tx = ctx.db.begin().await?;
    tx.raw("CREATE TABLE helpdesk_roles (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, is_agent BOOLEAN NOT NULL CHECK (is_agent IN (0,1)))").await?;
    tx.raw(
        "CREATE TABLE helpdesk_tickets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner INTEGER NOT NULL REFERENCES helpdesk_roles(id),
        subject TEXT NOT NULL, body TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','resolved'))
    )",
    )
    .await?;
    tx.raw("CREATE INDEX helpdesk_owner_idx ON helpdesk_tickets (owner)")
        .await?;
    tx.commit().await
}

#[cfg(feature = "category")]
struct Category;
#[cfg(feature = "category")]
impl Migration for Category {
    const APP_NAME: &'static str = "helpdesk";
    const MIGRATION_NAME: &'static str = "m_0002_category";
    const DEPENDENCIES: &'static [cot::db::migrations::MigrationDependency] =
        &[cot::db::migrations::MigrationDependency::migration(
            "helpdesk",
            "m_0001_initial",
        )];
    const OPERATIONS: &'static [Operation] = &[Operation::add_field()
        .table_name(cot::db::Identifier::new("helpdesk_tickets"))
        .field(
            cot::db::migrations::Field::new(
                cot::db::Identifier::new("category"),
                <String as cot::db::DatabaseField>::TYPE,
            )
            .set_null(true),
        )
        .build()];
}

pub const MIGRATIONS: &[&SyncDynMigration] = &[
    &Initial,
    #[cfg(feature = "category")]
    &Category,
];
