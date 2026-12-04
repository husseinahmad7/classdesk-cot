use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Document {
    version: u32,
    tables: Vec<Table>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Table {
    table: String,
    fields: Vec<Field>,
    unique_together: Vec<Vec<String>>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Field {
    name: String,
    column: String,
    #[serde(rename = "type")]
    kind: Kind,
    nullable: bool,
    primary_key: bool,
    unique: bool,
    references: Option<References>,
}

#[derive(Clone, Copy, Deserialize, PartialEq, Eq)]
enum Kind {
    AutoField,
    BigAutoField,
    IntegerField,
    TextField,
    BooleanField,
    ForeignKey,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct References {
    table: String,
    column: String,
    on_delete: Deletion,
    db_constraint: bool,
}

#[derive(Deserialize)]
enum Deletion {
    #[serde(rename = "CASCADE")]
    Cascade,
    #[serde(rename = "SET_NULL")]
    SetNull,
}

pub struct Translation {
    pub statements: Vec<String>,
    pub field_count: usize,
    pub fk_count: usize,
    pub unique_groups: usize,
}

fn identifier(name: &str) -> bool {
    let mut bytes = name.bytes();
    name.len() <= 63
        && !name.starts_with("sqlite_")
        && bytes.next().is_some_and(|b| b.is_ascii_lowercase())
        && bytes.all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

fn quoted(name: &str) -> String {
    // Only identifiers that passed identifier() reach this function.
    format!("\"{name}\"")
}

pub fn translate(input: &[u8]) -> Result<Translation, String> {
    if input.len() > 1_048_576 {
        return Err("input exceeds 1 MiB".into());
    }
    let document: Document =
        serde_json::from_slice(input).map_err(|error| format!("schema JSON: {error}"))?;
    if document.version != 1 || !(1..=64).contains(&document.tables.len()) {
        return Err("expected schema version 1 and 1–64 tables".into());
    }

    let mut table_names = BTreeSet::new();
    for table in &document.tables {
        if !identifier(&table.table) || !table_names.insert(table.table.as_str()) {
            return Err(format!("invalid or duplicate table {:?}", table.table));
        }
    }
    let mut statements = Vec::new();
    let mut field_count = 0;
    let mut fk_count = 0;
    let mut unique_groups = 0;
    for table in &document.tables {
        let name = table.table.as_str();
        let fail = |reason: &str| format!("table {name}: {reason}");
        if !(1..=128).contains(&table.fields.len()) || table.unique_together.len() > 128 {
            return Err(fail(
                "expected 1–128 fields and at most 128 compound uniqueness groups",
            ));
        }
        let mut columns = BTreeMap::new();
        let mut field_names = BTreeSet::new();
        let mut clauses = Vec::new();
        let mut has_id = false;
        for field in &table.fields {
            field_count += 1;
            let column = field.column.as_str();
            let fail_field = |reason: &str| fail(&format!("field {column:?}: {reason}"));
            if !identifier(column) || !identifier(&field.name) {
                return Err(fail_field(
                    "expected lowercase ASCII identifiers up to 63 bytes",
                ));
            }
            if columns.insert(column, field).is_some() || !field_names.insert(&field.name) {
                return Err(fail_field("duplicate logical field or database column"));
            }
            let col = quoted(column);
            if field.kind == Kind::AutoField || field.kind == Kind::BigAutoField {
                if has_id
                    || field.name != "id"
                    || column != "id"
                    || !field.primary_key
                    || field.nullable
                    || !field.unique
                    || field.references.is_some()
                {
                    return Err(fail_field(
                        "expected one non-null unique auto id as primary key",
                    ));
                }
                has_id = true;
                clauses.push(format!("{col} INTEGER PRIMARY KEY AUTOINCREMENT"));
                continue;
            }
            if field.primary_key || column == "id" || field.name == "id" {
                return Err(fail_field("only an auto id may be a primary key"));
            }
            let sql_type = if field.kind == Kind::TextField {
                "TEXT"
            } else {
                "INTEGER"
            };
            let mut clause = format!("{col} {sql_type}");
            if !field.nullable {
                clause.push_str(" NOT NULL");
            }
            if field.unique {
                clause.push_str(" UNIQUE");
            }
            if field.kind == Kind::BooleanField {
                clause.push_str(&format!(" CHECK ({col} IN (0, 1))"));
            }
            match (&field.references, field.kind) {
                (Some(relation), Kind::ForeignKey) => {
                    if !relation.db_constraint
                        || relation.column != "id"
                        || !table_names.contains(relation.table.as_str())
                    {
                        return Err(fail_field(
                            "foreign keys must constrain an included table's id",
                        ));
                    }
                    let on_delete = match relation.on_delete {
                        Deletion::Cascade => "CASCADE",
                        Deletion::SetNull if field.nullable => "SET NULL",
                        Deletion::SetNull => {
                            return Err(fail_field("SET_NULL needs a nullable field"));
                        }
                    };
                    fk_count += 1;
                    clause.push_str(&format!(
                        " REFERENCES {}(\"id\") ON DELETE {on_delete}",
                        quoted(&relation.table),
                    ));
                }
                (None, Kind::ForeignKey) => return Err(fail_field("missing foreign-key target")),
                (Some(_), _) => return Err(fail_field("references only allowed on foreign keys")),
                (None, _) => {}
            }
            clauses.push(clause);
        }
        if !has_id {
            return Err(fail("missing auto id"));
        }
        let mut groups = BTreeSet::new();
        for group in &table.unique_together {
            let members: BTreeSet<&str> = group.iter().map(String::as_str).collect();
            if !(2..=16).contains(&group.len())
                || members.len() != group.len()
                || members.iter().any(|member| !columns.contains_key(member))
            {
                return Err(fail(
                    "compound uniqueness needs 2–16 distinct existing columns",
                ));
            }
            if !groups.insert(members) {
                return Err(fail("repeated compound uniqueness group"));
            }
            unique_groups += 1;
            clauses.push(format!(
                "UNIQUE ({})",
                group
                    .iter()
                    .map(|col| quoted(col))
                    .collect::<Vec<_>>()
                    .join(", ")
            ));
        }
        statements.push(format!(
            "CREATE TABLE {} ({}) STRICT;",
            quoted(name),
            clauses.join(", ")
        ));
    }
    // SQLite resolves forward references after creation. All targets were validated
    // against included tables, each with a verified id; cycles need no rewrite.
    Ok(Translation {
        statements,
        field_count,
        fk_count,
        unique_groups,
    })
}
