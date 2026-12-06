-- Run this once in your Supabase SQL Editor to enable persistent Answer Bank & Role Archiving

create table if not exists interview_roles (
  id uuid primary key default gen_random_uuid(),
  role_key text unique not null,
  company_name text not null,
  role_title text not null,
  job_description text,
  brief_json jsonb,
  is_active boolean default true,
  created_at timestamptz default now()
);

create table if not exists interview_sessions (
  id uuid primary key default gen_random_uuid(),
  role_id uuid references interview_roles(id) on delete cascade,
  mode text not null,
  overall_score numeric,
  hiring_signal text,
  scorecard_json jsonb,
  cost_json jsonb,
  created_at timestamptz default now()
);

create table if not exists qa_bank (
  id uuid primary key default gen_random_uuid(),
  session_id uuid references interview_sessions(id) on delete cascade,
  role_id uuid references interview_roles(id) on delete cascade,
  topic text,
  question text not null,
  candidate_answer text not null,
  answer_score numeric,
  what_was_missing text,
  stronger_version text,
  created_at timestamptz default now()
);

create index if not exists idx_qa_bank_role on qa_bank(role_id);
create index if not exists idx_qa_bank_score on qa_bank(answer_score desc);
