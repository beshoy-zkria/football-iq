"""اختبار رجعي سريع: python scripts/backtest.py [أيام]"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import db, evaluate

days = int(sys.argv[1]) if len(sys.argv) > 1 else 200
db.init_db()
with db.connect() as conn:
    print(evaluate.backtest(conn, days=days))
    conn.commit()
    print(evaluate.backtest_summary(conn))
