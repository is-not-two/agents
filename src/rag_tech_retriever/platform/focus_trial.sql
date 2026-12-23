-- 时列 · 专注版邀请制体验环境（独立于 workspace_* 工作区数据）
-- 仅由管理员一次性执行（psql 以 postgres 身份），应用启动不会自动执行 DDL。
-- 运行角色：shilie_app（最小权限，仅该 schema 内表的 DML，无 DDL）。

CREATE SCHEMA IF NOT EXISTS focus_trial;
REVOKE ALL ON SCHEMA focus_trial FROM PUBLIC;
GRANT USAGE ON SCHEMA focus_trial TO shilie_app;

CREATE TABLE IF NOT EXISTS focus_trial.participants (
    id uuid PRIMARY KEY,
    label text NOT NULL DEFAULT '',
    code_hash text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    revoked_at timestamptz,
    last_login_at timestamptz
);

CREATE TABLE IF NOT EXISTS focus_trial.sessions (
    token_hash text PRIMARY KEY,
    participant_id uuid NOT NULL REFERENCES focus_trial.participants(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS focus_trial_sessions_participant_idx
    ON focus_trial.sessions(participant_id);

CREATE TABLE IF NOT EXISTS focus_trial.records (
    participant_id uuid NOT NULL REFERENCES focus_trial.participants(id) ON DELETE CASCADE,
    id text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('plan', 'wish', 'diary')),
    version integer NOT NULL CHECK (version >= 1),
    data jsonb NOT NULL,
    deleted boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (participant_id, id)
);
CREATE INDEX IF NOT EXISTS focus_trial_records_kind_idx
    ON focus_trial.records(participant_id, kind, deleted, updated_at DESC);

CREATE TABLE IF NOT EXISTS focus_trial.record_versions (
    participant_id uuid NOT NULL REFERENCES focus_trial.participants(id) ON DELETE CASCADE,
    record_id text NOT NULL,
    version integer NOT NULL CHECK (version >= 1),
    data jsonb NOT NULL,
    deleted boolean NOT NULL,
    action text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (participant_id, record_id, version)
);

CREATE TABLE IF NOT EXISTS focus_trial.private_vaults (
    participant_id uuid PRIMARY KEY REFERENCES focus_trial.participants(id) ON DELETE CASCADE,
    salt text NOT NULL,
    digest text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS focus_trial.ai_usage (
    participant_id uuid NOT NULL REFERENCES focus_trial.participants(id) ON DELETE CASCADE,
    day date NOT NULL,
    calls integer NOT NULL DEFAULT 0 CHECK (calls >= 0),
    PRIMARY KEY (participant_id, day)
);

REVOKE ALL ON ALL TABLES IN SCHEMA focus_trial FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA focus_trial TO shilie_app;
