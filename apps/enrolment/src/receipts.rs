//! Opt-in, app-local approval receipt proof. Does not contact any service.
use super::AddApproval;
use cot::db::{
    Database, DatabaseField, Identifier, Model,
    migrations::{Field, Migration, MigrationDependency, Operation},
    model,
};

#[derive(Debug)]
#[model(table_name = "approval_receipt_job")]
struct ReceiptJob {
    #[model(primary_key)]
    application_id: i64,
    attempts: i64,
    receipt: Option<String>,
}

pub(super) struct AddReceiptJobs;
impl Migration for AddReceiptJobs {
    const APP_NAME: &'static str = AddApproval::APP_NAME;
    const MIGRATION_NAME: &'static str = "m_0004_approval_receipts";
    const DEPENDENCIES: &'static [MigrationDependency] = &[MigrationDependency::migration(
        AddApproval::APP_NAME,
        AddApproval::MIGRATION_NAME,
    )];
    const OPERATIONS: &'static [Operation] = &[Operation::create_model()
        .table_name(<ReceiptJob as Model>::TABLE_NAME)
        .fields(&[
            Field::new(
                Identifier::new("application_id"),
                <i64 as DatabaseField>::TYPE,
            )
            .primary_key(),
            Field::new(Identifier::new("attempts"), <i64 as DatabaseField>::TYPE),
            Field::new(
                Identifier::new("receipt"),
                <Option<String> as DatabaseField>::TYPE,
            )
            .null(),
        ])
        .build()];
}

pub(super) fn table() -> &'static str {
    <ReceiptJob as Model>::TABLE_NAME
}

/// Deliver one known application ID. The unique row is both the durable job and
/// its local receipt. The predicate and write share one SQLite statement, so
/// duplicates cannot produce another receipt, even across worker processes.
pub async fn deliver(db: &Database, id: i64, transient: bool) -> cot::Result<&'static str> {
    if id <= 0 {
        return Err(std::io::Error::other("Application ID must be positive").into());
    }
    let completion = if transient {
        ""
    } else {
        ", receipt = 'approval-recorded'"
    };
    let sql = format!(
        "UPDATE {} SET attempts = attempts + 1{completion} WHERE application_id = ? AND receipt IS NULL",
        table()
    );
    let changed = db.raw_with(&sql, &[&id]).await?.rows_affected().0;
    Ok(match (changed, transient) {
        (0, _) => "No pending receipt for this application",
        (_, true) => "Transient failure simulated; receipt remains pending",
        (_, false) => "Local approval receipt recorded",
    })
}
