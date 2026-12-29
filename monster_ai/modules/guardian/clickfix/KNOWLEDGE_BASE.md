# ClickFix knowledge-base schema

The runtime knowledge base is a local JSON file:

`data/guardian/clickfix/knowledge_base.json`

On first run it is copied from `monster_ai/modules/guardian/clickfix/seed_knowledge_base.json`. Later seed ids that are missing from an existing runtime file are appended. Learned, approved, and rejected rows are left in place. Nothing in this file is uploaded.

## Top level

| Field | Type | Meaning |
|-------|------|---------|
| `schema_version` | integer | Schema revision. Current value: `1`. |
| `kb_version` | string | Semantic version. Patch bumps on learn, approve, or reject. |
| `updated_at` | string | UTC timestamp of the last write. |
| `description` | string | Optional human note. |
| `patterns` | array | Indicator patterns. |
| `history` | array | Version history of seed, learn, approve, and reject events. |
| `exported_at` | string | Present only on export files. |

## Pattern object

| Field | Type | Meaning |
|-------|------|---------|
| `id` | string | Stable id. Seed ids start with `cf-seed-`. Learned ids start with `cf-learned-`. |
| `status` | string | `pending`, `approved`, or `rejected`. |
| `category` | string | `command_pattern`, `page_wording`, `payload_feature`, or `process_behavior`. |
| `source` | string | `seed`, `learned`, or `human`. |
| `created_at` | string | UTC timestamp. |
| `reviewed_at` | string or null | Set when a person approves or rejects. |
| `reviewer` | string or null | Reviewer label. |
| `version` | integer | Pattern revision. Increments on review. |
| `variant_key` | string | Dedup key built from category, indicators, and optional lure phrases. |
| `indicators` | string array | Defensive feature names such as `powershell`, `encodedcommand`, `win+r`. |
| `match` | object | How later text is matched. See below. |
| `excerpt` | string | Redacted, truncated example. Not a full clipboard dump. |
| `notes` | string | Why the pattern exists. |

## Match object

`type` is one of:

- `all_indicators` — every name in `indicators` must be present in the extracted feature set. Optional `alt_indicators` is a second acceptable set.
- `any_phrase` — any string in `phrases` appears in the normalized text.
- `tokens_and_phrase` — required indicators are present **and** at least one phrase matches. Learned page wording uses this type.

Rejected patterns are ignored during matching. Approved patterns are matched first, then pending patterns. A pending match still produces a warning and is tagged `kb_status: pending`.

## Learning rules

1. A detection with verdict `yes` or `suspicious` may propose a new pattern.
2. The new pattern is stored as `pending`.
3. If `variant_key` already exists and is not rejected, nothing new is written.
4. Later detections consult the knowledge base before built-in rules and the optional local model.
5. A person reviews pending rows with the CLI or `POST /api/guardian/clickfix/kb/review`.
6. Export writes a full snapshot, including pending and rejected rows, plus `history`.

## History object

| Field | Type | Meaning |
|-------|------|---------|
| `kb_version` | string | Version after the change. |
| `at` | string | UTC timestamp. |
| `change` | string | `seed`, `seed_merge`, `learn_pending`, `approve`, or `reject`. |
| `detail` | string | Pattern id or seed note. |

## Privacy

- Store indicator names and a redacted excerpt only.
- Do not store unrelated clipboard history.
- Do not upload the knowledge base unless the operator exports and moves the file themselves.
