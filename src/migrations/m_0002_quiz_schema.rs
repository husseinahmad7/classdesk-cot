//! The immutable schema for the fictional Django compatibility slice.
use cot::db::{
    Result,
    migrations::{Migration, MigrationContext, MigrationDependency, Operation, migration_op},
};

const QUIZ_SCHEMA: &str = include_str!(concat!(env!("OUT_DIR"), "/quiz-schema.sql"));

#[migration_op]
async fn forwards(ctx: MigrationContext<'_>) -> Result<()> {
    let mut tx = ctx.db.begin().await?;
    for statement in QUIZ_SCHEMA.lines() {
        tx.raw(statement).await?;
    }
    tx.commit().await?;
    Ok(())
}

#[derive(Debug, Copy, Clone)]
pub(super) struct QuizSchema;

impl Migration for QuizSchema {
    const APP_NAME: &'static str = "classdesk";
    const MIGRATION_NAME: &'static str = "m_0002_quiz_schema";
    const DEPENDENCIES: &'static [MigrationDependency] = &[MigrationDependency::migration(
        "classdesk",
        "m_0001_initial",
    )];
    const OPERATIONS: &'static [Operation] = &[Operation::custom(forwards).build()];
}
