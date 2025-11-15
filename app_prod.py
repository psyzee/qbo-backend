#!/usr/bin/env python3
"""
qbo-backend: Production-ready Flask app (skeleton)
Endpoints:
/connect -> redirect to Intuit OAuth
/callback -> exchange code for tokens and save
/receipts -> return up to 50 most recent SalesReceipts (requires RECEIPTS_API_KEY)
"""

import os
import json
import logging
from datetime import datetime, timedelta
from urllib.parse import urlencode
from flask import Flask, redirect, request, jsonify, abort
from flask_cors import CORS
from sqlalchemy import create_engine, Column, Integer, String, DateTime, JSON, Text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import requests

# Configuration
QBO_CLIENT_ID = os.getenv("QBO_CLIENT_ID")
QBO_CLIENT_SECRET = os.getenv("QBO_CLIENT_SECRET")
QBO_REDIRECT_URI = os.getenv("QBO_REDIRECT_URI")
FRONTEND_URL = os.getenv("FRONTEND_URL")
RECEIPTS_API_KEY = os.getenv("RECEIPTS_API_KEY")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///tokens.db")
TOKEN_FILE = os.getenv("TOKEN_FILE", "tokens.json")

if not QBO_CLIENT_ID or not QBO_CLIENT_SECRET or not QBO_REDIRECT_URI:
    # not strict at import time to allow local dev; but log warning
    pass

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("qbo-backend")

# Flask app
app = Flask(__name__)
CORS(app, resources={r"/receipts": {"origins": FRONTEND_URL}})

# SQLAlchemy
Base = declarative_base()
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
Session = sessionmaker(bind=engine)
session = Session()

class Token(Base):
    __tablename__ = "tokens"
    id = Column(Integer, primary_key=True)
    realm_id = Column(String(128))
    access_token = Column(Text)
    refresh_token = Column(Text)
    scope = Column(String(256))
    token_type = Column(String(64))
    created_at = Column(DateTime, default=datetime.utcnow)
    raw = Column(JSON)

Base.metadata.create_all(engine)

# Helpers
def token_store_save(data):
    """Save token in Postgres/DB, fallback to file"""
    try:
        t = Token(
            realm_id = data.get("realmId") or data.get("realm_id"),
            access_token = data.get("access_token"),
            refresh_token = data.get("refresh_token"),
            scope = data.get("scope"),
            token_type = data.get("token_type"),
            raw = data
        )
        session.add(t)
        session.commit()
        logger.info("Saved token to DB.")
    except Exception as e:
        logger.exception("DB save failed, falling back to token file: %s", e)
        with open(TOKEN_FILE, "w") as f:
            json.dump(data, f)

def token_store_latest():
    """Return latest token dict or None"""
    try:
        t = session.query(Token).order_by(Token.created_at.desc()).first()
        if t:
            return {
                "access_token": t.access_token,
                "refresh_token": t.refresh_token,
                "realmId": t.realm_id,
                "raw": t.raw
            }
    except Exception:
        pass
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "r") as f:
            return json.load(f)
    return None

# OAuth endpoints
INTUIT_AUTHORIZE_URL = "https://appcenter.intuit.com/connect/oauth2"
INTUIT_TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"

@app.route("/connect")
def connect():
    """Redirect user to Intuit's OAuth page"""
    params = {
        "client_id": QBO_CLIENT_ID,
        "response_type": "code",
        "scope": "com.intuit.quickbooks.accounting openid profile email",
        "redirect_uri": QBO_REDIRECT_URI,
        "state": "qbo_connect_state_123"
    }
    url = INTUIT_AUTHORIZE_URL + "?" + urlencode(params)
    return redirect(url)

@app.route("/callback")
def callback():
    """Exchange code for tokens and store them"""
    code = request.args.get("code")
    realmId = request.args.get("realmId")
    if not code:
        return "Missing code", 400
    auth = (QBO_CLIENT_ID + ":" + QBO_CLIENT_SECRET).encode("utf-8")
    headers = {
        "Accept": "application/json"
    }
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": QBO_REDIRECT_URI
    }
    resp = requests.post(INTUIT_TOKEN_URL, data=data, headers=headers, auth=(QBO_CLIENT_ID, QBO_CLIENT_SECRET))
    if resp.status_code != 200:
        return jsonify({"error": "token_exchange_failed", "detail": resp.text}), 400
    token_data = resp.json()
    # attach realmId if present
    token_data["realmId"] = realmId
    token_store_save(token_data)
    # redirect back to frontend success page
    return redirect(FRONTEND_URL + "/?connected=1")

def refresh_access_token(refresh_token):
    headers = {"Accept": "application/json"}
    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token
    }
    resp = requests.post(INTUIT_TOKEN_URL, data=data, headers=headers, auth=(QBO_CLIENT_ID, QBO_CLIENT_SECRET))
    if resp.status_code == 200:
        token_data = resp.json()
        token_store_save(token_data)
        return token_data
    else:
        logger.error("Failed to refresh token: %s", resp.text)
        return None

# Simple caching for receipts (in-memory)
_cached = {"receipts": [], "fetched_at": None}

@app.route("/receipts")
def receipts():
    """Return up to 50 SalesReceipts normalized JSON. Requires RECEIPTS_API_KEY header."""
    key = request.headers.get("X-API-KEY") or request.args.get("api_key")
    if not RECEIPTS_API_KEY or key != RECEIPTS_API_KEY:
        abort(401, description="Invalid API key")
    # rate-limit-ish: if cached and fresh (5s) return cached
    from time import time
    if _cached["fetched_at"] and (time() - _cached["fetched_at"] < 4.5):
        return jsonify(_cached["receipts"])
    token = token_store_latest()
    if not token:
        return jsonify({"receipts": [], "message": "no_tokens"}), 200
    access_token = token.get("access_token")
    realmId = token.get("realmId")
    if not access_token or not realmId:
        return jsonify({"receipts": [], "message": "incomplete_token"}), 200
    # Build QBO query: fetch SalesReceipt entities
    query = "SELECT * FROM SalesReceipt ORDER BY MetaData.CreateTime DESC MAXRESULTS 50"
    url = f"https://quickbooks.api.intuit.com/v3/company/{realmId}/query?query=" + requests.utils.requote_uri(query)
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
        "User-Agent": "qbo-backend/1.0"
    }
    resp = requests.get(url, headers=headers)
    if resp.status_code == 401:
        # try to refresh
        token_refreshed = refresh_access_token(token.get("refresh_token"))
        if token_refreshed:
            access_token = token_refreshed.get("access_token")
            headers["Authorization"] = f"Bearer {access_token}"
            resp = requests.get(url, headers=headers)
    if resp.status_code != 200:
        logger.error("QBO API error: %s", resp.text)
        return jsonify({"receipts": [], "error": "qbo_api_error", "detail": resp.text}), 502
    data = resp.json()
    qb_receipts = data.get("QueryResponse", {}).get("SalesReceipt", [])
    # Normalize receipts
    normalized = []
    for r in qb_receipts:
        normalized.append({
            "id": r.get("Id"),
            "txn_date": r.get("TxnDate"),
            "total": r.get("TotalAmt"),
            "customer": r.get("CustomerRef", {}).get("name"),
            "billing_email": r.get("BillEmail", {}).get("Address") if r.get("BillEmail") else None,
            "line_items": [
                {
                    "name": li.get("ItemRef", {}).get("name") if li.get("ItemRef") else li.get("Description"),
                    "description": li.get("Description"),
                    "amount": li.get("Amount")
                } for li in r.get("Line", [])
            ],
            "meta": {
                "created": r.get("MetaData", {}).get("CreateTime"),
                "last_updated": r.get("MetaData", {}).get("LastUpdatedTime"),
                "txn_number": r.get("DocNumber"),
                "served_by": r.get("SalesRepRef", {}).get("name") if r.get("SalesRepRef") else None
            }
        })
    _cached["receipts"] = normalized
    _cached["fetched_at"] = time()
    return jsonify(normalized)

if __name__ == "__main__":
    # Local dev
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
