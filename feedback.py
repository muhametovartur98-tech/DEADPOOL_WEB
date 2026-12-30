import time
from datetime import datetime, timezone, timedelta
import auth


def init_feedback_tables():
    db = auth.connect()
    try:
        user_type = "BIGINT" if auth.DATABASE_URL else "INTEGER"
        if auth.DATABASE_URL:
            suggestion_id = "BIGSERIAL PRIMARY KEY"
        else:
            suggestion_id = "INTEGER PRIMARY KEY AUTOINCREMENT"

        auth.execute(db, f"""
            CREATE TABLE IF NOT EXISTS site_feedback (
                user_id {user_type} PRIMARY KEY
                    REFERENCES users(id) ON DELETE CASCADE,
                rating INTEGER NOT NULL CHECK (rating IN (-1, 1)),
                created_at BIGINT NOT NULL,
                updated_at BIGINT NOT NULL
            )
        """)
        auth.execute(db, f"""
            CREATE TABLE IF NOT EXISTS site_suggestions (
                id {suggestion_id},
                user_id {user_type} NOT NULL
                    REFERENCES users(id) ON DELETE CASCADE,
                suggestion TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'new',
                created_at BIGINT NOT NULL
            )
        """)
        auth.execute(
            db,
            "CREATE INDEX IF NOT EXISTS idx_site_suggestions_created "
            "ON site_suggestions(created_at)"
        )
        auth.execute(
            db,
            "CREATE INDEX IF NOT EXISTS idx_site_suggestions_user "
            "ON site_suggestions(user_id, created_at)"
        )
        db.commit()
    finally:
        db.close()


def set_site_rating(user_id, rating):
    if rating not in (-1, 1):
        raise ValueError("invalid_rating")
    now = int(time.time())
    db = auth.connect()
    try:
        auth.execute(db, """
            INSERT INTO site_feedback(user_id, rating, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                rating = excluded.rating,
                updated_at = excluded.updated_at
        """, (user_id, rating, now, now))
        db.commit()
    finally:
        db.close()


def get_user_feedback(user_id):
    db = auth.connect()
    try:
        row = auth.execute(
            db,
            "SELECT rating FROM site_feedback WHERE user_id = ?",
            (user_id,)
        ).fetchone()
        return {"rating": int(row["rating"]) if row else None}
    finally:
        db.close()


def save_site_suggestion(user_id, suggestion):
    suggestion = suggestion.strip()
    if len(suggestion) < 5 or len(suggestion) > 2000:
        raise ValueError("invalid_suggestion_length")

    now = int(time.time())
    db = auth.connect()
    try:
        recent = auth.execute(
            db,
            "SELECT COUNT(*) AS n FROM site_suggestions "
            "WHERE user_id = ? AND created_at >= ?",
            (user_id, now - 3600)
        ).fetchone()
        if int(recent["n"]) >= 5:
            raise ValueError("suggestion_rate_limited")

        auth.execute(
            db,
            "INSERT INTO site_suggestions(user_id, suggestion, status, created_at) "
            "VALUES (?, ?, 'new', ?)",
            (user_id, suggestion, now)
        )
        db.commit()
    finally:
        db.close()


def get_owner_feedback():
    db = auth.connect()
    try:
        counts = auth.execute(db, """
            SELECT
                SUM(CASE WHEN rating = 1 THEN 1 ELSE 0 END) AS likes,
                SUM(CASE WHEN rating = -1 THEN 1 ELSE 0 END) AS dislikes
            FROM site_feedback
        """).fetchone()

        likes = int(counts["likes"] or 0)
        dislikes = int(counts["dislikes"] or 0)
        total = likes + dislikes

        today = datetime.now(timezone.utc).date()
        start_day = today - timedelta(days=29)

        since = int(datetime.combine(
            start_day, datetime.min.time(), tzinfo=timezone.utc
        ).timestamp())

        until = int(datetime.combine(
            today + timedelta(days=1),
            datetime.min.time(),
            tzinfo=timezone.utc
        ).timestamp())

        rows = auth.execute(db, """
            SELECT rating, updated_at
            FROM site_feedback
            WHERE updated_at >= ? AND updated_at < ?
        """, (since, until)).fetchall()

        daily = {}
        for offset in range(30):
            day = (start_day + timedelta(days=offset)).strftime("%Y-%m-%d")
            daily[day] = {"date": day, "likes": 0, "dislikes": 0}

        for row in rows:
            day = datetime.fromtimestamp(
                int(row["updated_at"]), timezone.utc
            ).strftime("%Y-%m-%d")

            if day in daily:
                key = "likes" if int(row["rating"]) == 1 else "dislikes"
                daily[day][key] += 1

        suggestion_count = auth.execute(
            db, "SELECT COUNT(*) AS n FROM site_suggestions"
        ).fetchone()

        suggestions = auth.execute(db, """
            SELECT s.id, s.suggestion, s.status, s.created_at, u.email
            FROM site_suggestions s
            JOIN users u ON u.id = s.user_id
            ORDER BY s.created_at DESC
            LIMIT 50
        """).fetchall()

        return {
            "likes": likes,
            "dislikes": dislikes,
            "total": total,
            "positive_percent": round(likes * 100 / total, 1) if total else 0,
            "suggestion_count": int(suggestion_count["n"] or 0),
            "daily": list(daily.values()),
            "suggestions": [
                {
                    "id": int(row["id"]),
                    "email": row["email"],
                    "suggestion": row["suggestion"],
                    "status": row["status"],
                    "created_at": int(row["created_at"])
                }
                for row in suggestions
            ]
        }
    finally:
        db.close()
