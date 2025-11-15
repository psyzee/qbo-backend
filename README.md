# qbo-backend

Production-ready Flask backend for QuickBooks Online receipts.

## Files
- app_prod.py : Flask app and OAuth handling
- requirements.txt : Python dependencies
- migrate.sql : Postgres migration to create tokens table
- migrate.py : Simple migration runner
- Procfile : for Gunicorn on Render

## Environment Variables
- QBO_CLIENT_ID
- QBO_CLIENT_SECRET
- QBO_REDIRECT_URI (e.g. https://<backend>.onrender.com/callback)
- FRONTEND_URL (e.g. https://<frontend>.vercel.app)
- RECEIPTS_API_KEY
- DATABASE_URL
- TOKEN_FILE (optional; default tokens.json)

## Deploy (Render)
1. Create a new Web Service on Render from GitHub.
2. Set environment variables listed above.
3. Run `python migrate.py` (or enable migrations in deploy commands).
4. Start command: `gunicorn app_prod:app --workers 3 --bind 0.0.0.0:$PORT`
5. Configure QuickBooks App redirect URI to `https://<backend>.onrender.com/callback`

## Notes
- This is a concise, readable starter implementation. For production, add:
  * Proper token encryption at rest
  * Background worker for token refresh
  * Robust error handling and monitoring
