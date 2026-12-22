# Meko MCP — Tool Reference

Captured **2026-12-15** from the live `meko` MCP server: **49 tools**.
Re-checked **2026-12-16** against the live schemas: same 49 tools, and every parameter name, type, default and required flag still matches.
In Claude Code each tool is called as `mcp__meko__<tool_name>`.

## Conventions

**Notation in the tables below**

- **Req ✓** means the parameter is required. Everything else is optional.
- `string?`, `int?` and so on mean the value can be `null`, and its default is `null`.
- Every tool's schema sets `additionalProperties: false`, so the server rejects any parameter it doesn't know.

**Shared parameters**

- **`conversation_id`**: used for Langfuse trace nesting, and required by most tools. Call `conversation_create` once per session and reuse the `id` it returns.
- **`agent_id`**: the namespace for memories and conversations. A read with `agent_id=X` returns only the rows stored under exactly `X`.
  - Coding agents use `<client>:<repo-basename>`, for example `claude_code:meko`.
  - Other clients use a stable client name, for example `claude_desktop`.
  - If you omit it, the server uses the shared cross-project bucket `meko_agent`.
  - Rows from older installs are stored under `agent`.
- **`datapack_id`**: a datapack is an isolated workspace with its own memory store and knowledge base. Most tools fall back to the caller's default datapack. `knowledgebase_search` requires it. Conversation tools return `{"error":"datapack_id_required"}` when no default can be found.
- **Datapack management tools** (`datapack_create`, `datapack_update`, `datapack_delete`) don't take `agent_id`.
- ⚠ **The server requires `conversation_id` even where the schema marks it optional (`""`).** Confirmed 2026-12-15 on `datapack_search`, which returned `{"error": "conversation_id_required"}`; expect the same from the other tools that list it with a `""` default. A locally generated UUID works. You don't need to call `conversation_create` first, and calling it without a `datapack_id` would store a conversation in your default datapack.

**This project's datapack:** `pipeline-support`, `datapack_id` `e26f4765-1886-4d55-8cd3-4004b942bd91`. Pass it explicitly on every call; hackathon work stays out of the default datapack.

---

## Index

| Group | Tools |
|---|---|
| Conversations | `conversation_create`, `conversation_add_message`, `conversation_get`, `conversation_list`, `conversation_update`, `conversation_delete` |
| Retrieval | `context_search` |
| Memory | `memory_add`, `memory_search`, `memory_get_all`, `memory_get_by_id`, `memory_update`, `memory_delete_by_id`, `memory_delete_all`, `memory_promote` |
| Knowledge base | `knowledgebase_search`, `knowledgebase_upload_document`, `knowledgebase_document_status`, `knowledgebase_delete_document` |
| Artifacts (files) | `artifact_put`, `artifact_get` |
| Datapacks | `datapack_create`, `datapack_describe`, `datapack_list`, `datapack_search`, `datapack_update`, `datapack_delete`, `datapack_share`, `datapack_share_revoke` |
| Projects | `project_list`, `project_create`, `project_describe`, `project_update`, `project_delete`, `project_stats`, `project_folder_create`, `project_folder_update`, `project_folder_delete`, `project_add_datapack`, `project_remove_datapack`, `project_share`, `project_members`, `project_change_role`, `project_unshare` |
| Self-learning | `selflearning_status`, `selflearning_shortfalls`, `selflearning_query_log`, `selflearning_verify` |
| Telemetry | `track_token_usage` |

### Typical agent loop

1. `conversation_create`: get a `conversation_id`.
2. `context_search`: recall what's already known. It searches the conversation cache, memory and the knowledge base in parallel.
3. Do the work.
4. `conversation_add_message`: log the user and assistant turn. The server pulls durable memories from the user side.
5. `memory_add`: store an explicit fact or a correction.

---

## Conversations

### `conversation_create`
Creates a conversation container. Add turns to it with `conversation_add_message`.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `agent_id` | `string?` | | `null` | Conversations are scoped per agent. Use the same ID on every call. |
| `datapack_id` | `string?` | | `null` | Required when the server has no default for you. |
| `metadata` | `string?` | | `null` | A JSON **string**. |
| `run_id` | `string?` | | `null` | Optional run identifier. |
| `session_id` | `string` | | `""` | Dedup key, and the server honors it: the same `session_id` reconnects the same conversation. A non-hex ID is normalized deterministically into a 32-hex trace ID, so the `id` returned can differ from what you passed. If omitted, the server generates a new UUID. |
| `title` | `string?` | | `null` | Human-readable title. |

### `conversation_add_message`
Adds one turn (user input plus assistant output) to a conversation. The write is queued in the background, and the tool returns the new message ID immediately.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `conversation_id` | `string` | ✓ | | From `conversation_create`. |
| `input` | `string` | ✓ | | The user's prompt. |
| `output` | `string` | ✓ | | The assistant's response. |
| `agent_id` | `string?` | | `null` | Must match the one used in `conversation_create`. |
| `datapack_id` | `string?` | | `null` | Same rule as `conversation_create`. |
| `metadata` | `string?` | | `null` | A JSON string. |
| `plan` | `string[]` | | `null` | 2–4 single-sentence imperative actions. Don't number them. |
| `reasoning` | `string?` | | `null` | 1–3 sentences on why. |
| `seed` | `string?` | | `null` | Gives a deterministic message ID, so a hook and the MCP server writing the same turn deduplicate. |

### `conversation_get`
Gets one conversation. By default it returns only metadata and the message count.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | Returns the conversation only if it belongs to this agent. |
| `datapack_id` | `string?` | | `null` | |
| `include_messages` | `bool` | | `false` | `true` adds the full history: input, output and reasoning. |
| `limit` | `int` | | `100` | Maximum number of messages. |
| `offset` | `int` | | `0` | |

### `conversation_list`
Lists a datapack's conversations, most recently updated first.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `agent_id` | `string?` | | `null` | Used only to attribute the trace. |
| `conversation_id` | `string` | | `""` | Optional. Nests this call's trace. |
| `datapack_id` | `string?` | | `null` | Defaults to your default datapack. |
| `limit` | `int` | | `20` | |
| `offset` | `int` | | `0` | |

### `conversation_update`
Updates a conversation's title or metadata.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | Updates only if the conversation belongs to this agent. |
| `datapack_id` | `string?` | | `null` | |
| `metadata` | `string?` | | `null` | A JSON string. Replaces the existing metadata. Omit it to keep the current value. |
| `title` | `string?` | | `null` | Omit it to keep the current title. |

### `conversation_delete`
**Permanent.** Deletes the conversation, all its messages and its Langfuse traces.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | Deletes only if the conversation belongs to this agent. |
| `datapack_id` | `string?` | | `null` | |

---

## Retrieval

### `context_search`
The default first call for "what do we know about X". It searches the **conversation cache, memory and the knowledge base in parallel** and returns each source's results in its own labeled bucket. One source's results never hide another's. An empty bucket means nothing relevant was found; it doesn't mean an error.

How each source filters results:
- **Conversation:** gated by `CONVERSATION_HIT_DISTANCE`.
- **Memory:** no absolute floor in `auto` mode; it keeps mem0's full hybrid top-K. In `force_source="memory"` mode it applies the `memory_search_min_score` floor.
- **Knowledge base:** an absolute cutoff, `CONTEXT_SEARCH_KB_MAX_DISTANCE`, so an irrelevant query can return zero chunks.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `query` | `string` | ✓ | | Natural language. |
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | Scopes the memory and conversation lookups. |
| `datapack_id` | `string?` | | `null` | |
| `force_source` | `string` | | `"auto"` | `"auto"` (all three sources), `"conversation"`, `"memory"` or `"knowledge_base"`. A single source skips the other two entirely. |
| `limit` | `int` | | `10` | Maximum results **per source**. |
| `conversation_hit_distance` | `number?` | | `null` | Cosine distance from 0 to 2. Overrides the conversation gate for this call only; `2.0` admits everything. |
| `prompt` | `string?` | | `null` | The user's original question, when `query` is a rewrite of it. Written to the search log only; it doesn't change the results. |
| `verify` | `bool` | | `false` | Marks the call as a replay. Only the api_server's own replays are honored. Leave it `false`. |

---

## Memory

### `memory_add`
Stores a fact as a long-term memory: pgvector storage plus links to the entities it mentions.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `text` | `string` | ✓ | | The fact to store. |
| `conversation_id` | `string` | ✓ | | Used for trace nesting. Also becomes the row's `meko_conversation_id` tag. |
| `agent_id` | `string?` | | `null` | Which agent bucket stores it. Omitted → `meko_agent`. |
| `datapack_id` | `string?` | | `null` | |
| `messages` | `string?` | | `null` | A JSON string of `[{"role","content"}]`. When given, used instead of `text`. |
| `metadata` | `string?` | | `null` | A JSON string. |
| `run_id` | `string?` | | `null` | **Trace tag only.** It isn't stored on the row, so you can't filter by it later. To read these memories back by conversation, pass the `conversation_id` as `memory_search(run_id=...)`. |

### `memory_search`
Hybrid search over memories: vector similarity, keyword matching and an entity boost. Returns `{"results": [...]}`.

- Drops results whose **raw cosine score** is below `memory_search_min_score` (default 0.2), so `results` can be empty.
- Searches **across agents**: results are scoped by datapack and user, not by `agent_id`.
- Returns only **your own** private memories. Promoted memories aren't included by default; use `context_search` to find them.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `query` | `string` | ✓ | | |
| `conversation_id` | `string` | ✓ | | Trace nesting only. It does **not** filter results. |
| `agent_id` | `string?` | | `null` | Trace attribution only. |
| `datapack_id` | `string?` | | `null` | |
| `limit` | `int` | | `10` | |
| `run_id` | `string?` | | `null` | Filters to memories tagged with this `meko_conversation_id`. |

### `memory_get_all`
Lists memories, one page at a time. Results depend on your role in the datapack:
- **Owner or maintainer:** every member's memories, with the author of each and an `authors` rollup.
- **Contributor or viewer:** only your own.

Each page carries `total` and `total_pages`. Read the first page as a summary and ask the user what they want, rather than fetching every page.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | Trace attribution only. It never filters. |
| `datapack_id` | `string?` | | `null` | |
| `mine` | `bool` | | `false` | Narrows to your own memories. Ignored when `user_id` is set. |
| `page` | `int?` | | `null` (→1) | Starts at 1. |
| `page_size` | `int?` | | `null` (→20) | The server caps it at 100. |
| `promoted` | `bool` | | `false` | `true` lists promoted memories (`/promoted-memories`) instead. |
| `run_id` | `string?` | | `null` | Ignored. Kept for backward compatibility. |
| `user_id` | `string?` | | `null` | One member's memories. Honored only for an owner or maintainer. |

### `memory_get_by_id`
Gets one memory. Works on **your own** memories only.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `memory_id` | `string` | ✓ | | A valid UUID from `memory_search` or `memory_get_all`. |
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | |
| `datapack_id` | `string?` | | `null` | |

### `memory_update`
Overwrites a memory's text. Works on your own memories only.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `memory_id` | `string` | ✓ | | UUID. |
| `text` | `string` | ✓ | | The replacement text. |
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | Must match the `agent_id` that wrote it. |
| `datapack_id` | `string?` | | `null` | |

### `memory_delete_by_id`
**Permanent.** Deletes one memory. Works on your own memories only.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `memory_id` | `string` | ✓ | | UUID. |
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | Must match the `agent_id` that wrote it. |
| `datapack_id` | `string?` | | `null` | |

### `memory_delete_all`
**Permanent.** Deletes every memory that matches agent, user, datapack and, if given, `run_id`. The response's `scope` field echoes the values it actually used.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` → `meko_agent` | ⚠ Omitting it targets the shared bucket. |
| `datapack_id` | `string?` | | `null` → default datapack | A stdio server has no default, so pass it there. |
| `run_id` | `string?` | | `null` | Must be a conversation ID (32 hex characters, hyphens optional). Anything else returns `invalid_run_id`. |

### `memory_promote`
**One-way.** Moves memories from the private mem0 store into the datapack's shared knowledge base and promoted collection, then removes them from mem0. Owner or maintainer only; other roles get `403 FORBIDDEN`. You **can** promote memories that other members wrote.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `conversation_id` | `string` | ✓ | | |
| `memory_ids` | `string[]` | ✓ | | UUIDs. |
| `agent_id` | `string?` | | `null` | |
| `datapack_id` | `string?` | | `null` | |

---

## Knowledge base

### `knowledgebase_search`
Hybrid search (vector plus full-text) over uploaded documents. Each hit has a `match_type` of `semantic`, `keyword` or `hybrid`, and a `document_id`, but **no filename**.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `query` | `string` | ✓ | | |
| `conversation_id` | `string` | ✓ | | |
| `datapack_id` | `string` | ✓ | | **Required** here. |
| `agent_id` | `string?` | | `null` | |
| `limit` | `int` | | `10` | |
| `skip_conversation` | `bool` | | `false` | Deprecated. Does nothing. |

### `knowledgebase_upload_document`
Gets a **presigned S3 POST URL**. The tool never sees the file's bytes; you upload them yourself.

Upload flow:
1. **Check you can reach S3.** Run `curl -sS -o /dev/null -m 10 -w '%{http_code}' https://s3.amazonaws.com`. Any HTTP status means you can; a connection, DNS or proxy error means you can't, so don't call the tool.
2. **Call the tool.** It returns `url`, `fields` and `key`.
3. **POST the file** to `url` as `multipart/form-data`: every entry in `fields` **in the order given**, then the file bytes last as `file`. The URL lasts 5 minutes and accepts only a body of exactly `size` bytes with the SHA-256 `content_hash`.
4. **Poll** `knowledgebase_document_status(document_key=key)` until indexing finishes. A background watcher indexes the file once it lands in S3.

Upload rules:
- **Same content already uploaded:** the response has `already_uploaded: true`, an empty `url` and no `fields`. Nothing needs uploading.
- **Accepted extensions:** `.pdf .txt .text .md .json .csv .xml .html .htm`. Text files must be UTF-8.
- **Maximum size:** 5 MB on Free, 50 MB on Standard, 60 MB on Pro and above.
- **When to use it:** for content that should be **searchable**. To store a file and get it back whole, use `artifact_put`.

Errors:
- `VALIDATION_ERROR`: bad filename, size or hash, or a file over the size limit.
- `content_head_base64_required`: the file sample is missing.
- `FREE_TIER_KB_STORAGE_LIMIT` / `STANDARD_TIER_KB_STORAGE_LIMIT` (HTTP 402): no storage left. Tell the user to free space or upgrade; don't retry.
- S3 `EntityTooSmall` / `EntityTooLarge`: `size` was wrong. Call the tool again with the correct size.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `filename` | `string` | ✓ | | Include the extension. |
| `size` | `int` | ✓ | | Exact size in bytes. |
| `content_hash` | `string` | ✓ | | SHA-256 of the file, in hex. |
| `content_head_base64` | `string` | ✓ | | Base64 of the first **3072 bytes**, or the whole file if shorter. |
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | |
| `datapack_id` | `string?` | | `null` | |

### `knowledgebase_document_status`
Upload and indexing status. Poll every 10–30 seconds until the state is final.

Observed on 2026-12-15 with a 1 KB `.md` file:
- The `state` went from `awaiting_upload` (with an `upload.expires_at`) to `completed` within about 20 seconds of S3 returning `204`.
- On completion the response adds `document_status: "COMPLETED"` and `chunks_processed`.
- `knowledgebase_search` returned the file right away.
- Markdown list markers are removed from the indexed chunk text and the items run together with no space between them.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `document_key` | `string` | ✓ | | The `key` returned by `knowledgebase_upload_document`. |
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | |
| `datapack_id` | `string?` | | `null` | |

### `knowledgebase_delete_document`
**Permanent.** Deletes one document's chunks and metadata. Deleting the stored file from S3 is best-effort: check `s3_deleted` in the response. Get the `document_id` from `knowledgebase_search` hits.

Errors: `403` (not the owner, a maintainer or the uploader), `409 DOCUMENT_PROCESSING` (still indexing; retry later), `404`.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `document_id` | `string` | ✓ | | UUID. |
| `conversation_id` | `string` | ✓ | | |
| `datapack_id` | `string` | | `""` | Empty means the active datapack. |

---

## Artifacts (whole-file storage)

### `artifact_put`
Stores a file as-is. Files under 1 MB are stored in the database; files of 1 MB or more go to S3. Uploading the same bytes again returns the existing artifact. You fetch it back by its SHA-256 `content_hash`.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `filename` | `string` | ✓ | | Include the extension. |
| `content_base64` | `string` | ✓ | | The file's bytes, base64-encoded. |
| `content_type` | `string` | ✓ | | MIME type, for example `text/csv`. |
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | |
| `datapack_id` | `string?` | | `null` | |

### `artifact_get`
For files under 1 MB, returns `content_base64` inline. For 1 MB or more, writes the file to `~/.meko/artifacts/<hash>/<filename>` and returns `local_path`.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `content_hash` | `string` | ✓ | | SHA-256 from `artifact_put`. |
| `conversation_id` | `string` | ✓ | | |
| `agent_id` | `string?` | | `null` | |
| `datapack_id` | `string?` | | `null` | |

---

## Datapacks

### `datapack_create`
| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `name` | `string` | ✓ | | Must be unique across the platform. |
| `description` | `string` | | `""` | Worth setting here, at creation. |
| `folder_id` | `string?` | | `null` | Files the new datapack into a project folder. Only on deployments with the Projects feature; refused elsewhere. |
| `conversation_id` | `string` | | `""` | |
| `datapack_id` | `string?` | | `null` | Only routes the trace to the right Langfuse project. |

### `datapack_describe`
Count fields in the response:
- `memory_count`
- `collective_memory_count`
- `learnings_count`
- `knowledge_base_file_count` (can be null)
- `knowledge_chunk_count`
- `shared_knowledge_count` (can be null)
- `knowledge_count`: a deprecated alias of `knowledge_chunk_count`.

With `include_status=true` it also returns `agent_count`, `knowledge_base_count` (always 1; it is not a file count) and the provisioning status.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `datapack_id` | `string` | | `""` | Defaults to your default datapack. |
| `include_status` | `bool` | | `false` | |
| `conversation_id` | `string` | | `""` | |

### `datapack_list`
With no `query` and no `limit`, returns every datapack up to `DATAPACK_LIST_MAX_UNFILTERED` (1000); beyond that it returns `{"error":"too_many_datapacks"}`. With `query` and no `limit`, returns up to 100 matches. **Use `datapack_search` instead** for large accounts.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `query` | `string` | | `""` | Case-insensitive substring of the name. |
| `limit` | `int` | | `0` | Capped at 100. The result doesn't say whether more exist. |
| `conversation_id` | `string` | | `""` | |
| `datapack_id` | `string?` | | `null` | Trace routing only. |

### `datapack_search`
Paged search, and the recommended way to find a datapack's ID. Returns `next_cursor`, `has_more` and, if you ask for it, `total`.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `query` | `string` | | `""` | Case-insensitive substring of the name, up to 200 characters. |
| `name` | `string` | | `""` | Exact name match. |
| `grant` | `string` | | `""` | `owner`, `shared`, or empty for both. |
| `sort` | `string` | | `"created"` | `created` (newest first) or `name` (A–Z). |
| `limit` | `int` | | `20` | 1–100; values outside are clamped. |
| `cursor` | `string` | | `""` | `next_cursor` from the previous page. Keep the other filters the same. |
| `include_total` | `bool` | | `false` | Costs an extra count query. |
| `conversation_id` | `string` | | `""` | |
| `datapack_id` | `string?` | | `null` | Trace routing only. |

### `datapack_update`
At least one of `name`, `description` or `conversation_search_opt_out` must be given; otherwise it returns `nothing_to_update`. An empty string counts as "not provided", so you **can't clear** a description this way.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `datapack_id` | `string` | ✓ | | |
| `name` | `string?` | | `null` | |
| `description` | `string?` | | `null` | |
| `conversation_search_opt_out` | `bool?` | | `null` | `true` stops future conversation turns from being indexed for search; `false` turns it back on. Turns already indexed stay. |
| `conversation_id` | `string` | | `""` | |

### `datapack_delete`
**Permanent.** The datapack disappears at once and its contents are deleted in the background; the `deletion` field in the response describes that job. You can't delete your last datapack: that returns `LAST_DATAPACK`.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `datapack_id` | `string` | ✓ | | There's no default, so the wrong datapack can't be deleted by accident. |
| `conversation_id` | `string` | | `""` | |

### `datapack_share`
Invites **one** person by email. The invite grants nothing until they accept. Owner or maintainer only. Returns an invite ID.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `datapack_id` | `string` | ✓ | | |
| `email` | `string` | ✓ | | They don't need a Meko account yet. |
| `role` | `string` | ✓ | | `viewer`, `contributor` (or `member`), or `maintainer`. |
| `conversation_id` | `string` | | `""` | |

### `datapack_share_revoke`
Cancels a **pending** invite. If the person has already accepted, it returns `NOT_FOUND`; removing a member is done in the Cloud console.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `datapack_id` | `string` | ✓ | | |
| `invite_id` | `string` | ✓ | | The ID returned by `datapack_share`. |
| `conversation_id` | `string` | | `""` | |

---

## Projects
A project groups datapacks into folders around one outcome. Folders don't nest. Write operations are owner-only:
- A project **shared with you** is refused as *forbidden*.
- A project you **can't see** is refused as *not-found*.

Neither means you should create a replacement project.

### `project_list`
Lists the projects you own and the ones shared with you.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `conversation_id` | `string` | | `""` | |

### `project_create`
Ask the user for the description and the folders before calling. The api_server **requires at least one folder**.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_name` | `string` | ✓ | | |
| `description` | `string` | | `""` | |
| `folders` | `array?` | | `null` | Each entry is a name, or `{"folder_name": "...", "folder_description": "..."}`. If an older api_server returns a 400 for the object form, send plain names and set descriptions afterwards with `project_folder_update`. |
| `conversation_id` | `string` | | `""` | |

### `project_describe`
Returns the project's folders and the datapacks in each, with their descriptions. Use it to find a `folder_id`. The response includes `folder_total` (folders that matched) and `project.folder_count` (all folders).

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `folder_query` | `string` | | `""` | Case-insensitive substring of the folder name. |
| `limit` | `int` | | `0` | `0` returns all folders, uncapped. Otherwise capped at 200, with no warning in the response. |
| `offset` | `int` | | `0` | Advance it by the number of folders actually **received**, not by `limit`. |
| `conversation_id` | `string` | | `""` | |

### `project_update`
| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `project_name` | `string?` | | `null` | Omit it to keep the current name. |
| `description` | `string?` | | `null` | Omit it to keep the current description; `""` clears it. |
| `conversation_id` | `string` | | `""` | |

### `project_delete`
**Permanent** for the project's structure. The datapacks inside become **Unfiled** and keep working.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `conversation_id` | `string` | | `""` | |

### `project_stats`
Totals across every datapack in the project: searches, conversations, artifacts and indexed knowledge-base files.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `conversation_id` | `string` | | `""` | |

### `project_folder_create`
| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `folder_name` | `string` | ✓ | | Must be unique within the project. |
| `description` | `string` | | `""` | Searches use it to decide which folder a datapack belongs in. |
| `conversation_id` | `string` | | `""` | |

### `project_folder_update`
| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `folder_id` | `string` | ✓ | | |
| `folder_name` | `string?` | | `null` | Omit it to keep the current name. |
| `description` | `string?` | | `null` | Omit it to keep the current description; `""` clears it. |
| `conversation_id` | `string` | | `""` | |

### `project_folder_delete`
Datapacks inside the folder become Unfiled.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `folder_id` | `string` | ✓ | | |
| `conversation_id` | `string` | | `""` | |

### `project_add_datapack`
Files a datapack into a folder. If it's already in one, it **moves**. Needs ownership of the **datapack**, not of the project.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `datapack_id` | `string` | ✓ | | |
| `folder_id` | `string` | ✓ | | |
| `conversation_id` | `string` | | `""` | |

### `project_remove_datapack`
Takes a datapack out of its folder and leaves it Unfiled. The datapack isn't deleted. Needs ownership of the datapack.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `datapack_id` | `string` | ✓ | | |
| `conversation_id` | `string` | | `""` | |

### `project_share`
Shares the whole project with one person. Once they accept, the role applies to every datapack in the project, including datapacks filed later. An email with no Meko account is still invited. Owner-only.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `email` | `string` | ✓ | | |
| `role` | `string` | | `"viewer"` | `viewer`, `contributor` or `maintainer`. |
| `conversation_id` | `string` | | `""` | |

### `project_members`
Owner-only. Each row has a `user_id`, an `invite_id` and a `status`. **Use `status` to decide which ID to use:** `accepted` → `user_id`, `pending` → `invite_id`.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `conversation_id` | `string` | | `""` | |

### `project_change_role`
Changes an **accepted** member's role, and takes effect immediately. Only grants the project made are changed; grants made directly on a datapack keep their own role. Don't unshare and re-share to change a role.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `user_id` | `string` | ✓ | | From a `project_members` row with status `accepted`. |
| `role` | `string` | ✓ | | `viewer`, `contributor` or `maintainer`. |
| `conversation_id` | `string` | | `""` | |

### `project_unshare`
Removes the access the project granted, and stops new datapacks from granting it later. Pass **exactly one** of `user_id` (an accepted member) or `invite_id` (a pending invite). Direct datapack shares aren't touched.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `project_id` | `string` | ✓ | | |
| `user_id` | `string` | | `""` | For an accepted member. |
| `invite_id` | `string` | | `""` | For a pending invite. |
| `conversation_id` | `string` | | `""` | |

---

## Self-learning (search quality loop)
All four tools need the owner or maintainer role. They count only searches made through `context_search`.
Fix loop: `selflearning_status` → `selflearning_shortfalls` → fix with `memory_add` or `knowledgebase_upload_document` → `selflearning_verify`.

### `selflearning_status`
Returns these fields:
- `quality`: how many recent searches found a strong match.
- To-dos, each with `id` (`add_context`, `clarify_prompts`, `refresh_sources` or `check_source_errors`), `shortfall`, `searches`, `points` and up to 3 `examples`.
- `open_fixes`: the fix to-dos that have something to do.
- A breakdown of weak searches by band, category and reason.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `datapack_id` | `string` | | `""` | Defaults to your default datapack. |
| `last` | `string` | | `""` (→ 14d) | A window written as `Nd`, for example `7d`. |
| `conversation_id` | `string` | | `""` | |

### `selflearning_shortfalls`
Lists the distinct searches behind one to-do, most repeated first, 10 per page. Each row has `band`, `best_score`, `reason`, `count`, `state` (`open`, `unverified` or `verified`), `log_id`, `test_prompt_id` and `latest_run`.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `todo_id` | `string` | ✓ | | From `selflearning_status`. |
| `datapack_id` | `string` | | `""` | |
| `last` | `string` | | `""` (→ 14d) | |
| `page` | `int` | | `1` | |
| `conversation_id` | `string` | | `""` | |

### `selflearning_query_log`
The search log, newest first, 10 rows per page, with `has_more`. Pass `log_id` to read one search in full instead; the other filters are then ignored.

Possible values:
- **Reasons:** `nothing_matched`, `below_floor`, `weak_match`, `partial_match`, `vague_prompt`, `stale_source`, `source_not_searched`, `source_error`.
- **Categories:** `coverage`, `quality`, `error`.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `band` | `string` | | `"low"` | `low`, `mid`, `high`, `all`, or a comma list such as `low,mid`. |
| `category` | `string` | | `""` | |
| `reason` | `string` | | `""` | |
| `last` | `string` | | `"7d"` | The log keeps about 30 days. |
| `log_id` | `string` | | `""` | One search, in full. |
| `page` | `int` | | `1` | |
| `datapack_id` | `string` | | `""` | |
| `conversation_id` | `string` | | `""` | |

### `selflearning_verify`
Replays a weak search and reports its band before and after.
- Run it **after** adding a fix. With nothing added since the last run, it returns `nothing_added_since_last_run`.
- Each replay counts against your search limit, at most 10 per minute per user on a datapack.
- `indexing: true` means a new document may not be searchable yet; run it again later.
- Needs a key with write scope.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `log_id` | `string` | | `""` | Saves this search as a test prompt and replays it. |
| `test_prompt_id` | `string` | | `""` | Replays an already saved test prompt. Pass this **or** `log_id`, not both. |
| `datapack_id` | `string` | | `""` | |
| `conversation_id` | `string` | | `""` | |

---

## Telemetry

### `track_token_usage`
Records one Langfuse generation with `usage = {input, output, total}` so the free-tier counters reflect token spend.

| Param | Type | Req | Default | Notes |
|---|---|---|---|---|
| `conversation_id` | `string` | ✓ | | Chooses the trace the record is attached to. |
| `name` | `string` | ✓ | | For example `"LLM Response"`, `"LLM Summarization"`, `"Entity Extraction"`, `"Embedding (KB query)"` or `"Embedding (conversation)"`. |
| `input_tokens` | `int` | | `0` | |
| `output_tokens` | `int` | | `0` | `0` for embeddings. |
| `total_tokens` | `int?` | | `null` | Defaults to input plus output. |
| `model` | `string?` | | `null` | For example `"gpt-4o-mini"`. |
| `message_id` | `string?` | | `null` | From `conversation_add_message`, to tie spend to a turn. |
| `datapack_id` | `string?` | | `null` | Routes the record to the right tenant. |
