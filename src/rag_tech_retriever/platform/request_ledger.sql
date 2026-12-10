-- 请求台账：只存路径模板/状态/业务码/耗时/身份类别，不存正文、cookie、IP。
-- 由部署脚本以超级用户执行；应用角色只有 INSERT/SELECT 与该序列的使用权。
BEGIN;
CREATE TABLE IF NOT EXISTS public.request_ledger (
  id bigserial PRIMARY KEY,
  request_id text NOT NULL,
  at timestamptz NOT NULL DEFAULT now(),
  module text NOT NULL,
  method text NOT NULL,
  path text NOT NULL,
  status integer NOT NULL,
  code text NOT NULL DEFAULT '',
  duration_ms integer NOT NULL,
  actor_kind text NOT NULL DEFAULT 'anonymous'
);
CREATE INDEX IF NOT EXISTS request_ledger_at ON public.request_ledger(at DESC);
CREATE INDEX IF NOT EXISTS request_ledger_module_at ON public.request_ledger(module, at DESC);
CREATE INDEX IF NOT EXISTS request_ledger_errors ON public.request_ledger(at DESC) WHERE status >= 400;
REVOKE ALL ON public.request_ledger FROM PUBLIC;
GRANT SELECT, INSERT ON public.request_ledger TO shilie_pvapp;
GRANT USAGE, SELECT ON SEQUENCE public.request_ledger_id_seq TO shilie_pvapp;
COMMIT;
