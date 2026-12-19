-- Add play_format (LAN/Online), stage, and map veto JSON to cs2_matches
ALTER TABLE public.cs2_matches ADD COLUMN IF NOT EXISTS play_format TEXT;
ALTER TABLE public.cs2_matches ADD COLUMN IF NOT EXISTS stage TEXT;
ALTER TABLE public.cs2_matches ADD COLUMN IF NOT EXISTS map_veto_json JSONB;
