from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_dance.contrib.google import make_google_blueprint, google
import sqlite3, os, pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from dotenv import load_dotenv
from functools import wraps

load_dotenv()

app = Flask(__name__)
app.secret_key = os.urandom(24)

# ── Google OAuth ───────────────────────────────────────────────────────────────
app.config["GOOGLE_OAUTH_CLIENT_ID"]     = os.getenv("GOOGLE_CLIENT_ID")
app.config["GOOGLE_OAUTH_CLIENT_SECRET"] = os.getenv("GOOGLE_CLIENT_SECRET")
os.environ['OAUTHLIB_INSECURE_TRANSPORT'] = '1'  # localhost dev only

google_bp = make_google_blueprint(
    scope=["openid",
           "https://www.googleapis.com/auth/userinfo.email",
           "https://www.googleapis.com/auth/userinfo.profile"],
    redirect_to="after_login",
    reprompt_select_account=True
)
app.register_blueprint(google_bp, url_prefix="/login")

# ── DB ─────────────────────────────────────────────────────────────────────────
DB_PATH = 'database.db'

CATEGORY_COLORS = {
    'Food': '#ff6b35', 'Transport': '#4f8ef7', 'Hotel': '#9b6dff',
    'Activities': '#00c896', 'Shopping': '#f5a623', 'Other': '#6b7494',
}

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS trips (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trip_name TEXT NOT NULL,
        user_email TEXT NOT NULL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS members (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trip_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        FOREIGN KEY (trip_id) REFERENCES trips(id))''')
    c.execute('''CREATE TABLE IF NOT EXISTS expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trip_id INTEGER NOT NULL,
        paid_by TEXT NOT NULL,
        amount REAL NOT NULL,
        category TEXT,
        description TEXT,
        expense_date TEXT,
        FOREIGN KEY (trip_id) REFERENCES trips(id))''')
    conn.commit()
    conn.close()

# ── Auth helpers ───────────────────────────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

# ── Auth routes ────────────────────────────────────────────────────────────────
@app.route('/login')
def login():
    if 'user' in session:
        return redirect(url_for('dashboard'))
    return render_template('login.html')

@app.route('/login/google/start')
def google_login():
    return redirect(url_for('google.login'))

@app.route('/after_login')
def after_login():
    if not google.authorized:
        flash('Google login failed. Please try again.')
        return redirect(url_for('login'))
    resp = google.get('/oauth2/v2/userinfo')
    if not resp.ok:
        flash('Could not fetch your Google profile.')
        return redirect(url_for('login'))
    info = resp.json()
    session['user'] = {
        'name':    info.get('name', 'User'),
        'email':   info.get('email', ''),
        'picture': info.get('picture', ''),
        'initial': info.get('name', 'U')[0].upper()
    }
    return redirect(url_for('dashboard'))

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ── App routes ─────────────────────────────────────────────────────────────────
@app.route('/')
@login_required
def dashboard():
    user  = session['user']
    conn  = get_db()
    trips = conn.execute(
        'SELECT * FROM trips WHERE user_email=? ORDER BY id DESC', (user['email'],)
    ).fetchall()
    trip_data = []
    for trip in trips:
        m = conn.execute('SELECT COUNT(*) as cnt FROM members WHERE trip_id=?', (trip['id'],)).fetchone()
        e = conn.execute('SELECT COUNT(*) as cnt, COALESCE(SUM(amount),0) as total FROM expenses WHERE trip_id=?', (trip['id'],)).fetchone()
        trip_data.append({'id': trip['id'], 'trip_name': trip['trip_name'],
                          'member_count': m['cnt'], 'expense_count': e['cnt'], 'total': e['total']})
    conn.close()
    return render_template('dashboard.html', trips=trip_data, user=user)

@app.route('/create_trip', methods=['GET', 'POST'])
@login_required
def create_trip():
    user = session['user']
    if request.method == 'POST':
        name = request.form['trip_name'].strip()
        if name:
            conn = get_db()
            conn.execute('INSERT INTO trips (trip_name, user_email) VALUES (?,?)', (name, user['email']))
            conn.commit()
            conn.close()
            return redirect(url_for('dashboard'))
    return render_template('create_trip.html', user=user)

@app.route('/add_member/<int:trip_id>', methods=['GET', 'POST'])
@login_required
def add_member(trip_id):
    user    = session['user']
    conn    = get_db()
    trip    = conn.execute('SELECT * FROM trips WHERE id=?', (trip_id,)).fetchone()
    members = conn.execute('SELECT * FROM members WHERE trip_id=?', (trip_id,)).fetchall()
    if request.method == 'POST':
        name = request.form['name'].strip()
        if name:
            conn.execute('INSERT INTO members (trip_id, name) VALUES (?,?)', (trip_id, name))
            conn.commit()
            return redirect(url_for('add_member', trip_id=trip_id))
    conn.close()
    return render_template('add_member.html', trip=trip, members=members, user=user)

@app.route('/add_expense/<int:trip_id>', methods=['GET', 'POST'])
@login_required
def add_expense(trip_id):
    user     = session['user']
    conn     = get_db()
    trip     = conn.execute('SELECT * FROM trips WHERE id=?', (trip_id,)).fetchone()
    members  = conn.execute('SELECT * FROM members WHERE trip_id=?', (trip_id,)).fetchall()
    expenses = conn.execute('SELECT * FROM expenses WHERE trip_id=? ORDER BY id DESC', (trip_id,)).fetchall()
    if request.method == 'POST':
        conn.execute(
            'INSERT INTO expenses (trip_id,paid_by,amount,category,description,expense_date) VALUES (?,?,?,?,?,?)',
            (trip_id, request.form['paid_by'], float(request.form['amount']),
             request.form['category'], request.form['description'].strip(), request.form['expense_date']))
        conn.commit()
        return redirect(url_for('add_expense', trip_id=trip_id))
    conn.close()
    return render_template('add_expense.html', trip=trip, members=members, expenses=expenses, user=user)
@app.route('/delete_trip/<int:trip_id>')
@login_required
def delete_trip(trip_id):
    conn = get_db()
    conn.execute('DELETE FROM expenses WHERE trip_id=?', (trip_id,))
    conn.execute('DELETE FROM members WHERE trip_id=?', (trip_id,))
    conn.execute('DELETE FROM trips WHERE id=?', (trip_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('dashboard'))
@app.route('/delete_expense/<int:expense_id>/<int:trip_id>')
@login_required
def delete_expense(expense_id, trip_id):
    conn = get_db()
    conn.execute('DELETE FROM expenses WHERE id=?', (expense_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('add_expense', trip_id=trip_id))

@app.route('/settlement/<int:trip_id>')
@login_required
def settlement(trip_id):
    user     = session['user']
    conn     = get_db()
    trip     = conn.execute('SELECT * FROM trips WHERE id=?', (trip_id,)).fetchone()
    members  = conn.execute('SELECT name FROM members WHERE trip_id=?', (trip_id,)).fetchall()
    expenses = conn.execute('SELECT * FROM expenses WHERE trip_id=?', (trip_id,)).fetchall()
    conn.close()

    member_names = [m['name'] for m in members]
    n = len(member_names)

    if n == 0 or len(expenses) == 0:
        return render_template('settlement.html', trip=trip, user=user,
                               error="Add at least one member and one expense.",
                               transactions=[], chart_bar=None, chart_donut=None,
                               total=0, share=0, balances=[])

    df            = pd.DataFrame([dict(e) for e in expenses])
    total_expense = df['amount'].sum()
    equal_share   = total_expense / n
    paid_map      = df.groupby('paid_by')['amount'].sum().to_dict()

    balances = []
    for name in member_names:
        paid    = paid_map.get(name, 0.0)
        balance = round(paid - equal_share, 2)
        balances.append({'name': name, 'paid': round(paid, 2),
                         'share': round(equal_share, 2), 'balance': balance})

    creditors = [[b['name'],  b['balance']] for b in balances if b['balance'] >  0.005]
    debtors   = [[b['name'], -b['balance']] for b in balances if b['balance'] < -0.005]
    creditors.sort(key=lambda x: -x[1])
    debtors.sort(key=lambda x: -x[1])

    transactions = []
    i = j = 0
    while i < len(debtors) and j < len(creditors):
        amt = round(min(debtors[i][1], creditors[j][1]), 2)
        transactions.append({'payer': debtors[i][0], 'receiver': creditors[j][0], 'amount': amt})
        debtors[i][1]   -= amt
        creditors[j][1] -= amt
        if debtors[i][1]   < 0.005: i += 1
        if creditors[j][1] < 0.005: j += 1

    chart_bar   = _generate_bar_chart(member_names, balances, trip_id)
    chart_donut = _generate_donut_chart(df, trip_id)

    return render_template('settlement.html', trip=trip, user=user,
                           total=round(total_expense, 2), share=round(equal_share, 2),
                           balances=balances, transactions=transactions,
                           chart_bar=chart_bar, chart_donut=chart_donut, error=None)


def _generate_bar_chart(member_names, balances, trip_id):
    paid_vals = [b['paid']  for b in balances]
    share_val = balances[0]['share'] if balances else 0
    fig, ax = plt.subplots(figsize=(8, 4.5))
    fig.patch.set_facecolor('#ffffff')
    ax.set_facecolor('#ffffff')
    colors = ['#10b981' if p >= share_val else '#f43f5e' for p in paid_vals]
    bars = ax.bar(range(len(member_names)), paid_vals, width=0.5,
                  color=colors, edgecolor='#e3e8f0', linewidth=0.8, zorder=3)
    ax.axhline(y=share_val, color='#ff6b35', linewidth=2, linestyle='--', zorder=4)
    for bar, val in zip(bars, paid_vals):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + max(paid_vals) * 0.02,
                f'₹{val:.0f}', ha='center', va='bottom', color='#1a1f2e', fontsize=10, fontweight='bold')
    ax.set_xticks(range(len(member_names)))
    ax.set_xticklabels(member_names, color='#1a1f2e', fontsize=11)
    ax.tick_params(axis='y', colors='#6b7494')
    ax.set_ylabel('Amount Paid (₹)', color='#6b7494', fontsize=11)
    ax.set_title('Contribution vs Fair Share', color='#1a1f2e', fontsize=13, fontweight='bold', pad=14)
    ax.spines[['top', 'right', 'left', 'bottom']].set_visible(False)
    ax.yaxis.grid(True, color='#eef1f8', linestyle='--')
    ax.set_axisbelow(True)
    legend_patches = [
        mpatches.Patch(color='#10b981', label='Gets back money'),
        mpatches.Patch(color='#f43f5e', label='Owes money'),
        mpatches.Patch(color='#ff6b35', label=f'Fair Share ₹{share_val:.0f}'),
    ]
    ax.legend(handles=legend_patches, facecolor='#ffffff', edgecolor='#e3e8f0', labelcolor='#1a1f2e', fontsize=9)
    plt.tight_layout()
    os.makedirs('static', exist_ok=True)
    fname = f'bar_{trip_id}.png'
    plt.savefig(f'static/{fname}', dpi=130, bbox_inches='tight', facecolor='#ffffff')
    plt.close()
    return fname


def _generate_donut_chart(df, trip_id):
    if 'category' not in df.columns:
        return None
    cat_totals = df.groupby('category')['amount'].sum()
    labels  = cat_totals.index.tolist()
    sizes   = cat_totals.values.tolist()
    colors  = [CATEGORY_COLORS.get(l, '#6b7494') for l in labels]
    total   = sum(sizes)
    fig, ax = plt.subplots(figsize=(6, 5))
    fig.patch.set_facecolor('#ffffff')
    wedges, _ = ax.pie(sizes, labels=None, colors=colors, startangle=90,
                       wedgeprops={'linewidth': 3, 'edgecolor': '#ffffff'}, pctdistance=0.75)
    ax.add_artist(plt.Circle((0, 0), 0.55, fc='#ffffff'))
    ax.text(0,  0.08, f'₹{total:.0f}', ha='center', va='center', fontsize=13, fontweight='bold', color='#1a1f2e')
    ax.text(0, -0.15, 'Total',          ha='center', va='center', fontsize=9,  color='#6b7494')
    legend_labels = [f'{l}  ₹{s:.0f}' for l, s in zip(labels, sizes)]
    ax.legend(wedges, legend_labels, loc='lower center', bbox_to_anchor=(0.5, -0.18),
              ncol=2, fontsize=9, facecolor='#ffffff', edgecolor='#e3e8f0', labelcolor='#1a1f2e')
    ax.set_title('Expenses by Category', color='#1a1f2e', fontsize=13, fontweight='bold', pad=10)
    plt.tight_layout()
    os.makedirs('static', exist_ok=True)
    fname = f'donut_{trip_id}.png'
    plt.savefig(f'static/{fname}', dpi=130, bbox_inches='tight', facecolor='#ffffff')
    plt.close()
    return fname


if __name__ == '__main__':
    init_db()
    print("✅  SplitPulse is running  →  http://127.0.0.1:5000")
    app.run(debug=True)
