Process and upload optimized videos to Supabase Storage with faststart + compression.

## Usage
Provide the local file path and the Supabase Storage path as arguments:
```
/optimize-video /path/to/local/video.mp4 Storage/Path/filename.mp4
```

## Instructions

1. Run ffmpeg to compress and add faststart:
```bash
ffmpeg -y -i "$LOCAL_PATH" \
  -c:v libx264 -crf 23 -preset medium \
  -c:a aac -b:a 128k \
  -movflags +faststart \
  "/tmp/optimized_video.mp4"
```

2. Show the before/after file sizes and compression ratio.

3. Upload to Supabase Storage bucket `$SUPABASE_VIDEO_BUCKET` on project `$PROD_PROJECT_REF` using the service role key (get it via `supabase projects api-keys --project-ref $PROD_PROJECT_REF`). Use curl with `x-upsert: true` header to overwrite if the file already exists.

> **The two variables:** set `PROD_PROJECT_REF` and `SUPABASE_VIDEO_BUCKET` in the `env` block of your local Claude settings. Fallback: `mcp__supabase__list_projects`, then ask the user which project and bucket. Keep the literal project ref out of committed files.

4. Verify the upload by checking the Content-Length header of the uploaded file.

5. Clean up the temp file.

If the user provides just a local path without a storage path, ask them for the Supabase Storage path (e.g., `courses/intro/lesson-1.mp4`).

## Settings
- Codec: H.264 (libx264), CRF 23, preset medium
- Audio: AAC 128kbps
- Always enable faststart (`-movflags +faststart`)
- Bucket: `$SUPABASE_VIDEO_BUCKET`
- Supabase project: `$PROD_PROJECT_REF`
