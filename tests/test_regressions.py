"""
test_regressions.py — Stage 1A security and correctness regression tests.

Each test class targets a specific bug or hardening fix and was written
to fail before the corresponding fix was applied.
"""
import pytest

import app as app_module
from app import create_app
from models import db, User


class TestSecretKeyAndSessionConfig:
    """Tests for fail-fast SECRET_KEY handling and session cookie flags."""

    def test_production_requires_secret_key(self, monkeypatch, tmp_path):
        """create_app('production') must fail fast when EXPENSEFLOW_SECRET_KEY is missing."""
        monkeypatch.delenv('EXPENSEFLOW_SECRET_KEY', raising=False)
        monkeypatch.setenv(
            'EXPENSEFLOW_DATABASE_URI',
            f"sqlite:///{(tmp_path / 'prod_missing_key.db').as_posix()}",
        )

        with pytest.raises(RuntimeError, match='EXPENSEFLOW_SECRET_KEY'):
            create_app('production')

    @pytest.mark.parametrize(
        'bad_key',
        [
            '',
            '   ',
            'too-short-secret',
            'x' * 31,
            '  ' + ('x' * 31) + '  ',
            'dev-only-fallback-change-in-prod-!@#',
            '  dev-only-fallback-change-in-prod-!@#  ',
            '       test-only-secret-key       ',
        ],
    )
    def test_production_rejects_blank_short_or_fallback_secret_key(
        self, monkeypatch, tmp_path, bad_key
    ):
        """create_app('production') must reject blank, <32-char, or fallback keys (even padded)."""
        monkeypatch.setenv('EXPENSEFLOW_SECRET_KEY', bad_key)
        monkeypatch.setenv(
            'EXPENSEFLOW_DATABASE_URI',
            f"sqlite:///{(tmp_path / 'prod_bad_key.db').as_posix()}",
        )

        with pytest.raises(RuntimeError, match='EXPENSEFLOW_SECRET_KEY'):
            create_app('production')

    def test_production_strips_surrounding_whitespace_from_valid_secret_key(
        self, monkeypatch, tmp_path
    ):
        """Validated stripped key must match the active app.secret_key."""
        db_file = tmp_path / 'prod_stripped.db'
        strong_key = 'prod-secret-key-with-at-least-32-chars!!'
        monkeypatch.setenv('EXPENSEFLOW_SECRET_KEY', f'  {strong_key}\n')
        monkeypatch.setenv('EXPENSEFLOW_DATABASE_URI', f"sqlite:///{db_file.as_posix()}")

        prod_app = create_app('production')
        try:
            assert prod_app.secret_key == strong_key
        finally:
            with prod_app.app_context():
                db.engine.dispose()

    def test_production_sets_secure_session_cookie_flags(self, monkeypatch, tmp_path):
        """Production must set strict session cookie flags and use configured DB URI."""
        db_file = tmp_path / 'prod_cookies.db'
        expected_uri = f"sqlite:///{db_file.as_posix()}"
        strong_key = 'prod-secret-key-with-at-least-32-chars!!'
        assert len(strong_key) >= 32
        monkeypatch.setenv('EXPENSEFLOW_SECRET_KEY', strong_key)
        monkeypatch.setenv('EXPENSEFLOW_DATABASE_URI', expected_uri)

        prod_app = create_app('production')
        try:
            assert prod_app.secret_key == strong_key
            assert prod_app.config['SESSION_COOKIE_SECURE'] is True
            assert prod_app.config['SESSION_COOKIE_HTTPONLY'] is True
            assert prod_app.config['SESSION_COOKIE_SAMESITE'] == 'Lax'
            assert prod_app.config['SQLALCHEMY_DATABASE_URI'] == expected_uri
            assert not db_file.exists()
            with prod_app.app_context():
                db.create_all()
                assert db_file.exists()
        finally:
            with prod_app.app_context():
                db.engine.dispose()

    def test_development_allows_fallback_secret_key_and_http_cookies(
        self, monkeypatch, tmp_path
    ):
        """Development mode allows local fallback secret key and HTTP cookies."""
        db_file = tmp_path / 'dev.db'
        expected_uri = f"sqlite:///{db_file.as_posix()}"
        monkeypatch.delenv('EXPENSEFLOW_SECRET_KEY', raising=False)
        monkeypatch.setenv('EXPENSEFLOW_DATABASE_URI', expected_uri)

        dev_app = create_app('development')
        try:
            assert dev_app.secret_key
            assert dev_app.config['SESSION_COOKIE_SECURE'] is False
            assert dev_app.config['SESSION_COOKIE_HTTPONLY'] is True
            assert dev_app.config['SESSION_COOKIE_SAMESITE'] == 'Lax'
            assert dev_app.config['SQLALCHEMY_DATABASE_URI'] == expected_uri
        finally:
            with dev_app.app_context():
                db.engine.dispose()

    def test_module_app_attribute_fails_fast_without_secret_key(
        self, monkeypatch, tmp_path
    ):
        """Accessing app.app (WSGI entrypoint) without a secret key must fail fast."""
        monkeypatch.delenv('EXPENSEFLOW_SECRET_KEY', raising=False)
        monkeypatch.delenv('EXPENSEFLOW_ENV', raising=False)
        monkeypatch.setenv(
            'EXPENSEFLOW_DATABASE_URI',
            f"sqlite:///{(tmp_path / 'wsgi_fail.db').as_posix()}",
        )
        monkeypatch.setattr(app_module, '_app', None, raising=False)

        with pytest.raises(RuntimeError, match='EXPENSEFLOW_SECRET_KEY'):
            _ = app_module.app

    def test_production_login_set_cookie_header_flags(self, monkeypatch, tmp_path):
        """Real Set-Cookie header on HTTPS /login in production must include HttpOnly, Secure, SameSite=Lax."""
        import re

        db_file = tmp_path / 'prod_set_cookie.db'
        monkeypatch.setenv('EXPENSEFLOW_SECRET_KEY', 'prod-secret-key-with-at-least-32-chars!!')
        monkeypatch.setenv('EXPENSEFLOW_DATABASE_URI', f"sqlite:///{db_file.as_posix()}")

        prod_app = create_app('production')
        try:
            with prod_app.app_context():
                db.create_all()
                u = User(username='produser', email='produser@example.com')
                u.set_password('strongpass123')
                db.session.add(u)
                db.session.commit()

            c = prod_app.test_client()
            get_resp = c.get('/login', base_url='https://example.test')
            assert get_resp.status_code == 200
            html = get_resp.data.decode('utf-8')
            match = re.search(
                r'name=["\']csrf_token["\'][^>]+value=["\']([^"\']+)["\']'
                r'|value=["\']([^"\']+)["\'][^>]+name=["\']csrf_token["\']',
                html,
            )
            assert match
            token = match.group(1) or match.group(2)

            post_resp = c.post(
                '/login',
                base_url='https://example.test',
                headers={'Referer': 'https://example.test/login'},
                data={'username': 'produser', 'password': 'strongpass123', 'csrf_token': token},
                follow_redirects=False,
            )
            assert post_resp.status_code == 302
            set_cookies = post_resp.headers.getlist('Set-Cookie')
            session_cookies = [h for h in set_cookies if h.startswith('session=')]
            assert len(session_cookies) == 1
            header = session_cookies[0]
            attrs = {part.strip().lower() for part in header.split(';')[1:]}
            assert 'httponly' in attrs
            assert 'secure' in attrs
            assert 'samesite=lax' in attrs
        finally:
            with prod_app.app_context():
                db.engine.dispose()


class TestLoginEnumeration:
    """Tests ensuring /login does not reveal whether an account exists."""

    def test_unknown_user_and_wrong_password_return_identical_response(
        self, client, user
    ):
        """Both unknown user and wrong password must redirect to /login with the same error."""
        resp_unknown = client.post(
            '/login',
            data={'username': 'no_such_user', 'password': 'wrongpassword'},
            follow_redirects=False,
        )
        resp_wrong_pw = client.post(
            '/login',
            data={'username': user.username, 'password': 'wrongpassword'},
            follow_redirects=False,
        )

        assert resp_unknown.status_code == 302
        assert resp_wrong_pw.status_code == 302
        assert resp_unknown.headers['Location'].endswith('/login')
        assert resp_wrong_pw.headers['Location'].endswith('/login')

        page_unknown = client.post(
            '/login',
            data={'username': 'no_such_user', 'password': 'wrongpassword'},
            follow_redirects=True,
        )
        page_wrong_pw = client.post(
            '/login',
            data={'username': user.username, 'password': 'wrongpassword'},
            follow_redirects=True,
        )

        assert b'Invalid username/email or password.' in page_unknown.data
        assert b'Invalid username/email or password.' in page_wrong_pw.data
        assert b'User does not exist' not in page_unknown.data
        assert b'Invalid password' not in page_wrong_pw.data


class TestEditProfileValidation:
    """Tests for /edit_profile validation, email password gate, avatars, and IntegrityError."""

    def test_missing_form_keys_handled_without_error(self, auth_client, user):
        """Submitting empty form data must flash validation error, not raise 400/500."""
        resp = auth_client.post('/edit_profile', data={}, follow_redirects=True)
        assert resp.status_code == 200
        assert b'Username must be at least 3 characters long.' in resp.data
        db.session.expire_all()
        assert db.session.get(User, user.id).username == 'alice'

    @pytest.mark.parametrize('bad_username', ['ab', 'a' * 31, 'bad user!', 'alice-1'])
    def test_invalid_username_rejected(self, auth_client, user, bad_username):
        resp = auth_client.post(
            '/edit_profile',
            data={'username': bad_username, 'email': user.email},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        db.session.expire_all()
        assert db.session.get(User, user.id).username == 'alice'

    @pytest.mark.parametrize('bad_email', ['notanemail', '@example.com', 'a@.com', 'a b@c.com'])
    def test_invalid_email_rejected(self, auth_client, user, bad_email):
        resp = auth_client.post(
            '/edit_profile',
            data={
                'username': user.username,
                'email': bad_email,
                'current_password': 'password123',
            },
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert b'valid email' in resp.data
        db.session.expire_all()
        assert db.session.get(User, user.id).email == 'alice@test.com'

    def test_email_change_requires_current_password(self, auth_client, user):
        """Changing email without valid current_password must be rejected."""
        resp_missing = auth_client.post(
            '/edit_profile',
            data={'username': user.username, 'email': 'alice_new@test.com'},
            follow_redirects=True,
        )
        assert resp_missing.status_code == 200
        assert b'Current password is required' in resp_missing.data

        resp_wrong = auth_client.post(
            '/edit_profile',
            data={
                'username': user.username,
                'email': 'alice_new@test.com',
                'current_password': 'wrong-password',
            },
            follow_redirects=True,
        )
        assert resp_wrong.status_code == 200
        assert b'Current password is required' in resp_wrong.data

        db.session.expire_all()
        assert db.session.get(User, user.id).email == 'alice@test.com'

    def test_email_change_succeeds_with_valid_current_password(self, auth_client, user):
        resp = auth_client.post(
            '/edit_profile',
            data={
                'username': user.username,
                'email': 'alice_new@test.com',
                'current_password': 'password123',
            },
            follow_redirects=True,
        )
        assert resp.status_code == 200
        db.session.expire_all()
        assert db.session.get(User, user.id).email == 'alice_new@test.com'

    @pytest.mark.parametrize('bad_avatar', ['avatar_0', 'avatar_41', 'avatar-1', 'evil'])
    def test_invalid_avatar_rejected(self, auth_client, user, bad_avatar):
        resp = auth_client.post(
            '/edit_profile',
            data={
                'username': user.username,
                'email': user.email,
                'avatar': bad_avatar,
            },
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert b'valid avatar' in resp.data
        db.session.expire_all()
        assert db.session.get(User, user.id).avatar == 'avatar_1'

    @pytest.mark.parametrize('stored_avatar', ['avatar_1', 'avatar_16', 'avatar_40'])
    def test_existing_stored_avatars_pass(self, auth_client, user, stored_avatar):
        resp = auth_client.post(
            '/edit_profile',
            data={
                'username': user.username,
                'email': user.email,
                'avatar': stored_avatar,
            },
            follow_redirects=True,
        )
        assert resp.status_code == 200
        db.session.expire_all()
        assert db.session.get(User, user.id).avatar == stored_avatar

    def test_avatars_css_defines_class_for_every_avatar_id(self):
        from pathlib import Path
        import re
        from blueprints.auth import AVATAR_COUNT

        css_path = Path(__file__).resolve().parent.parent / 'static' / 'avatars.css'
        css_text = css_path.read_text(encoding='utf-8')
        defined = set(re.findall(r'\.avatar-(\d+)\b', css_text))
        expected = {str(i) for i in range(1, AVATAR_COUNT + 1)}
        assert expected <= defined

    def test_duplicate_username_or_email_rejected(self, auth_client, user, user2):
        resp_u = auth_client.post(
            '/edit_profile',
            data={'username': user2.username, 'email': user.email},
            follow_redirects=True,
        )
        assert b'Username already exists' in resp_u.data

        resp_e = auth_client.post(
            '/edit_profile',
            data={
                'username': user.username,
                'email': user2.email,
                'current_password': 'password123',
            },
            follow_redirects=True,
        )
        assert b'Email already in use' in resp_e.data

    def test_integrity_error_handled_without_500(self, auth_client, user, monkeypatch):
        from sqlalchemy.exc import IntegrityError

        def raise_integrity_error():
            raise IntegrityError('UPDATE user', {}, Exception('UNIQUE constraint failed'))

        monkeypatch.setattr(db.session, 'commit', raise_integrity_error)
        resp = auth_client.post(
            '/edit_profile',
            data={'username': 'alice_renamed', 'email': user.email},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert b'already in use' in resp.data


class TestSetBudgetValidation:
    """Tests for /set_budget validation while preserving recurring budgets."""

    def test_missing_form_keys_handled_without_error(self, auth_client, user):
        from models import Budget

        resp = auth_client.post('/set_budget', data={}, follow_redirects=True)
        assert resp.status_code == 200
        assert Budget.query.filter_by(user_id=user.id).count() == 0

    @pytest.mark.parametrize('bad_month', ['', '0', '00', '13', 'abc', '٠٥', '０５'])
    def test_invalid_month_rejected(self, auth_client, user, bad_month):
        from models import Budget

        resp = auth_client.post(
            '/set_budget',
            data={'month': bad_month, 'year': '2026', 'budget': '5000'},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert b'valid month' in resp.data
        assert Budget.query.filter_by(user_id=user.id).count() == 0

    @pytest.mark.parametrize('bad_year', ['', '1999', '2101', '99999', 'abcd', '٢٠٢٦', '２０２６'])
    def test_invalid_year_rejected(self, auth_client, user, bad_year):
        from models import Budget

        resp = auth_client.post(
            '/set_budget',
            data={'month': '05', 'year': bad_year, 'budget': '5000'},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert b'valid year' in resp.data
        assert Budget.query.filter_by(user_id=user.id).count() == 0

    @pytest.mark.parametrize('bad_amount', ['', '0', '-50', 'nan', 'inf', '-inf', 'abc', '200000000'])
    def test_invalid_budget_amount_rejected(self, auth_client, user, bad_amount):
        from models import Budget

        resp = auth_client.post(
            '/set_budget',
            data={'month': '05', 'year': '2026', 'budget': bad_amount},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert Budget.query.filter_by(user_id=user.id).count() == 0

    def test_valid_monthly_and_recurring_budget_preserved(self, auth_client, user):
        from models import Budget

        resp1 = auth_client.post(
            '/set_budget',
            data={'month': '5', 'year': '2026', 'budget': '4500'},
            follow_redirects=True,
        )
        assert resp1.status_code == 200
        db.session.expire_all()
        row = Budget.query.filter_by(user_id=user.id, year_month='2026-05').first()
        assert row is not None and row.amount_paise == 450_000
        assert db.session.get(User, user.id).recurring_budget_paise is None

        resp2 = auth_client.post(
            '/set_budget',
            data={'month': '06', 'year': '2026', 'budget': '6000', 'recurring': '1'},
            follow_redirects=True,
        )
        assert resp2.status_code == 200
        db.session.expire_all()
        row2 = Budget.query.filter_by(user_id=user.id, year_month='2026-06').first()
        assert row2 is not None and row2.amount_paise == 600_000
        assert db.session.get(User, user.id).recurring_budget_paise == 600_000


class TestPdfExportEscaping:
    """Tests ensuring ReportLab PDF export escapes user-supplied XML characters."""

    def test_pdf_export_escapes_xml_chars_in_description_and_email(
        self, auth_client, user
    ):
        from datetime import date as py_date
        from models import Expense

        u = db.session.get(User, user.id)
        u.email = 'alice&bob@test.com'
        db.session.add(Expense(
            user_id=user.id,
            date=py_date(2026, 7, 10),
            category='Shopping',
            amount_paise=49_900,
            description='Coffee <b>bold & <online> snacks',
            payment_method='UPI',
        ))
        db.session.add(Expense(
            user_id=user.id,
            date=py_date(2026, 7, 11),
            category='Food',
            amount_paise=12_000,
            description=('A' * 44) + '&Z',
            payment_method='Cash',
        ))
        db.session.commit()

        resp = auth_client.get('/export/pdf?month=2026-07')
        assert resp.status_code == 200
        assert resp.headers['Content-Type'] == 'application/pdf'
        assert resp.headers.get('Cache-Control') == 'no-store'
        assert resp.data.startswith(b'%PDF-')

    def test_pdf_export_uses_ascii_rs_prefix_and_over_budget_label(self, auth_client, user):
        import io
        from datetime import date as py_date
        import pdfplumber
        from models import Budget, Expense

        db.session.add(Budget(user_id=user.id, year_month='2026-08', amount_paise=200_000))
        db.session.add(Expense(
            user_id=user.id,
            date=py_date(2026, 8, 5),
            category='Food',
            amount_paise=123_450,
            description='Groceries',
            payment_method='UPI',
        ))
        db.session.commit()

        under_resp = auth_client.get('/export/pdf?month=2026-08')
        assert under_resp.status_code == 200
        assert under_resp.headers.get('Cache-Control') == 'no-store'
        with pdfplumber.open(io.BytesIO(under_resp.data)) as pdf:
            under_text = pdf.pages[0].extract_text()
        assert 'REMAINING' in under_text
        assert 'OVER BUDGET' not in under_text
        assert 'Rs. 1,234.50' in under_text
        assert 'Rs. 765.50' in under_text
        assert 'n1,234.50' not in under_text

        # Push over budget and verify OVER BUDGET label + large-amount rendering
        db.session.add(Expense(
            user_id=user.id,
            date=py_date(2026, 8, 12),
            category='Transport',
            amount_paise=126_600,
            description='Cab pass',
            payment_method='Credit Card',
        ))
        db.session.commit()

        over_resp = auth_client.get('/export/pdf?month=2026-08')
        assert over_resp.status_code == 200
        with pdfplumber.open(io.BytesIO(over_resp.data)) as pdf:
            over_text = pdf.pages[0].extract_text()
        assert 'OVER BUDGET' in over_text
        assert 'Rs. 2,500.50' in over_text
        assert 'Rs. 500.50' in over_text
        assert 'n2,500.50' not in over_text

    def test_pdf_export_handles_max_expense_amount(self, auth_client, user):
        import io
        from datetime import date as py_date
        import pdfplumber
        from models import Expense

        db.session.add(Expense(
            user_id=user.id,
            date=py_date(2026, 9, 1),
            category='Home',
            amount_paise=1_000_000_000,  # Rs. 10,000,000.00
            description='Large purchase',
            payment_method='Net Banking',
        ))
        db.session.commit()

        resp = auth_client.get('/export/pdf?month=2026-09')
        assert resp.status_code == 200
        with pdfplumber.open(io.BytesIO(resp.data)) as pdf:
            text = pdf.pages[0].extract_text()
        assert 'Rs. 10,000,000.00' in text


class TestDashboardRecentTransactions:
    """Tests ensuring /dashboard shows the 5 newest transactions, not the 5 oldest."""

    def test_dashboard_displays_five_newest_expenses(self, auth_client, user):
        from datetime import date as py_date
        from models import Expense

        entries = [
            ('2026-01-01', 'Oldest-1'),
            ('2026-01-02', 'Oldest-2'),
            ('2026-01-03', 'Recent-3'),
            ('2026-01-04', 'Recent-4'),
            ('2026-01-05', 'Recent-5'),
            ('2026-01-07', 'Recent-6'),
            ('2026-01-07', 'Recent-7'),
        ]
        for dt, desc in entries:
            db.session.add(Expense(
                user_id=user.id,
                date=py_date.fromisoformat(dt),
                category='Food',
                amount_paise=5_000,
                description=desc,
                payment_method='UPI',
            ))
        db.session.commit()

        resp = auth_client.get('/dashboard')
        assert resp.status_code == 200
        html = resp.data.decode('utf-8')

        for label in ['Recent-7', 'Recent-6', 'Recent-5', 'Recent-4', 'Recent-3']:
            assert label in html
        assert 'Oldest-1' not in html
        assert 'Oldest-2' not in html
        assert html.index('Recent-7') < html.index('Recent-6') < html.index('Recent-5')


class TestDashboardAndServiceWorker:
    """Tests for dashboard asset 404 removal and sw.js fetch resilience."""

    def test_dashboard_does_not_reference_missing_chart_css(self, auth_client):
        resp = auth_client.get('/dashboard')
        assert resp.status_code == 200
        assert b'chart.umd.min.css' not in resp.data

    def test_sw_js_every_fetch_branch_resolves_to_valid_response_when_fetch_rejects(
        self, client
    ):
        import json
        import shutil
        import subprocess

        node = shutil.which('node')
        if not node:
            pytest.skip('Node.js not available to execute sw.js')

        sw_resp = client.get('/sw.js')
        assert sw_resp.status_code == 200
        sw_code = sw_resp.data.decode('utf-8')

        harness = r"""
const fs = require('fs');
const vm = require('vm');
const swCode = fs.readFileSync(0, 'utf8');

class FakeResponse {
  constructor(body = '', init = {}) {
    this.body = body;
    this.status = init.status ?? 200;
    this.statusText = init.statusText ?? 'OK';
    this.ok = this.status >= 200 && this.status < 300;
    this.headers = init.headers || {};
  }
  clone() { return new FakeResponse(this.body, { status: this.status, statusText: this.statusText, headers: this.headers }); }
}

const listeners = {};
const cacheStore = new Map([['/offline', new FakeResponse('OFFLINE_PAGE', { status: 200 })]]);

const context = {
  URL,
  Response: FakeResponse,
  console: { log() {}, warn() {}, error() {} },
  self: {
    addEventListener(type, fn) { listeners[type] = fn; },
    skipWaiting() {},
    clients: { claim() {} },
  },
  caches: {
    async open() { return { async addAll() {}, async put() {} }; },
    async keys() { return []; },
    async delete() { return true; },
    async match(req) {
      const key = typeof req === 'string' ? req : new URL(req.url).pathname;
      return cacheStore.get(key);
    },
  },
  fetch: async () => { throw new TypeError('Failed to fetch'); },
};

vm.runInNewContext(swCode, context);

async function dispatchFetch(url, { mode = 'cors', destination = '', accept = '*/*' } = {}) {
  let responded = null;
  const event = {
    request: {
      url,
      method: 'GET',
      mode,
      destination,
      headers: { get(name) { return name.toLowerCase() === 'accept' ? accept : null; } },
    },
    respondWith(promise) { responded = promise; },
  };
  listeners.fetch(event);
  const res = await responded;
  if (!(res instanceof FakeResponse)) {
    throw new Error(`Invalid non-Response returned for ${url}: ${String(res)}`);
  }
  return { status: res.status, body: res.body };
}

(async () => {
  const results = {
    staticMiss: await dispatchFetch('http://127.0.0.1/static/missing.css'),
    navOffline: await dispatchFetch('http://127.0.0.1/dashboard', { mode: 'navigate', destination: 'document', accept: 'text/html' }),
    nonNavDashboard: await dispatchFetch('http://127.0.0.1/dashboard', { mode: 'cors', accept: '*/*' }),
    manifestMiss: await dispatchFetch('http://127.0.0.1/manifest.json', { mode: 'cors', accept: '*/*' }),
  };
  cacheStore.clear();
  results.navOfflineNoCache = await dispatchFetch('http://127.0.0.1/dashboard', { mode: 'navigate', destination: 'document', accept: 'text/html' });
  console.log(JSON.stringify(results));
})().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
"""
        proc = subprocess.run(
            [node, '-e', harness],
            input=sw_code,
            text=True,
            capture_output=True,
            timeout=10,
        )
        assert proc.returncode == 0, f"sw.js rejected under offline fetch:\n{proc.stderr}"
        results = json.loads(proc.stdout)
        assert results['staticMiss']['status'] >= 400
        assert results['navOffline']['body'] == 'OFFLINE_PAGE'
        assert results['nonNavDashboard']['status'] >= 400
        assert results['manifestMiss']['status'] >= 400
        assert results['navOfflineNoCache']['status'] == 503


class TestUiPolishAndLayout:
    """Tests for cursor-glow removal, standard 16px root scale, compact form controls, BFCache theme sync, and review table spacing."""

    def test_cursor_glow_removed_from_base_templates_and_css(self, client, auth_client):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        css_text = (root / 'static' / 'main.css').read_text(encoding='utf-8')
        assert '.cursor-glow' not in css_text
        assert 'html {\n    font-size: 16px;' in css_text
        assert '.form-control.form-control-sm' in css_text
        assert '.form-select.form-select-sm' in css_text

        for path in ('/', '/dashboard', '/imports'):
            html = auth_client.get(path).data.decode('utf-8')
            assert 'cursorGlow' not in html
            assert 'cursor-glow' not in html
            assert 'main.css?v=2.8' in html

    def test_bfcache_theme_sync_and_no_history_mutation(self, client, auth_client):
        import json
        from pathlib import Path
        import re
        import shutil
        import subprocess

        root = Path(__file__).resolve().parent.parent
        for folder in ('templates', 'static'):
            for file_path in (root / folder).rglob('*'):
                if file_path.suffix in ('.html', '.js'):
                    content = file_path.read_text(encoding='utf-8')
                    assert 'pushState' not in content
                    assert 'replaceState' not in content

        dash_html = auth_client.get('/dashboard').data.decode('utf-8')
        assert '__efApplyTheme' in dash_html
        assert "addEventListener('pageshow'" in dash_html
        assert "addEventListener('storage'" in dash_html

        node = shutil.which('node')
        if node:
            scripts = re.findall(r'<script>([\s\S]*?)</script>', dash_html)
            # Run head theme initializer (first inline script) + toggle/pageshow block (last base script before page scripts)
            head_script = next(s for s in scripts if '__efApplyTheme' in s)
            toggle_script = next(s for s in scripts if "addEventListener('pageshow'" in s)
            harness = r"""
const vm = require('vm');
const listeners = {};
const toggleBtnListeners = [];
let attrTheme = null;
const storage = new Map([['ef-theme', 'dark']]);
const meta = { content: '' };
const eventsDispatched = [];

const context = {
  document: {
    documentElement: {
      getAttribute(k) { return k === 'data-theme' ? attrTheme : null; },
      setAttribute(k, v) { if (k === 'data-theme') attrTheme = v; },
    },
    getElementById(id) { return id === 'metaThemeColor' ? meta : null; },
    querySelectorAll(sel) {
      if (sel === '.ef-flash') return [];
      if (sel === '.theme-toggle') return [{ addEventListener(t, fn) { if (t === 'click') toggleBtnListeners.push(fn); } }];
      return [];
    },
  },
  localStorage: {
    getItem(k) { return storage.has(k) ? storage.get(k) : null; },
    setItem(k, v) { storage.set(k, v); },
  },
  CustomEvent: function(type, init) { this.type = type; this.detail = init && init.detail; },
  window: {
    matchMedia() { return { matches: false }; },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    dispatchEvent(ev) { eventsDispatched.push(ev); },
  },
};
vm.runInNewContext(process.argv[1], context);
const initialTheme = attrTheme;
vm.runInNewContext(process.argv[2], context);

// Toggle dark -> light cleanly without BFCache yet
toggleBtnListeners[0]();
const afterToggle = attrTheme;
const afterToggleMeta = meta.content;

// Simulate browser pressing Back onto a BFCache-frozen snapshot that still had data-theme="dark"
attrTheme = 'dark';
meta.content = '#0A0A0F';
const prevDispatchCount = eventsDispatched.length;
listeners.pageshow.forEach(fn => fn({ persisted: true }));

console.log(JSON.stringify({
  initialTheme,
  afterToggle,
  afterToggleMeta,
  afterPageshowTheme: attrTheme,
  afterPageshowMeta: meta.content,
  themechangeFiredOnRestore: eventsDispatched.slice(prevDispatchCount).map(e => e.detail && e.detail.theme),
}));
"""
            proc = subprocess.run(
                [node, '-e', harness, head_script, toggle_script],
                text=True,
                capture_output=True,
                timeout=10,
            )
            assert proc.returncode == 0, proc.stderr
            res = json.loads(proc.stdout)
            assert res['initialTheme'] == 'dark'
            assert res['afterToggle'] == 'light'
            assert res['afterToggleMeta'] == '#4F46E5'
            assert res['afterPageshowTheme'] == 'light'
            assert res['afterPageshowMeta'] == '#4F46E5'
            assert res['themechangeFiredOnRestore'] == ['light']

    def test_offline_page_uses_valid_free_icon(self, client):
        resp = client.get('/offline')
        assert resp.status_code == 200
        assert b'fa-wifi-slash' not in resp.data
        assert b'fa-circle-exclamation' in resp.data

        sw_text = client.get('/sw.js').data.decode('utf-8')
        assert "expenseflow-v7" in sw_text
        assert "'/static/main.css?v=2.8'" in sw_text
        assert "'/static/avatars.css'" in sw_text

    def test_import_review_method_column_prevents_select_truncation(self, auth_client):
        import io
        import re

        csv_bytes = b'Date,Description,Amount\n2026-10-01,POS STARBUCKS,-120.00\n'
        up = auth_client.post(
            '/imports',
            data={'bank_profile': 'signed_iso', 'statement_file': (io.BytesIO(csv_bytes), 'ui.csv')},
            content_type='multipart/form-data',
            follow_redirects=False,
        )
        batch_id = int(re.search(r'/imports/(\d+)', up.headers['Location']).group(1))
        html = auth_client.get(f'/imports/{batch_id}').data.decode('utf-8')
        assert 'min-width: 164px;' in html
        assert 'container-xxl' in html


class TestLoggingPrivacy:
    """Tests ensuring auth logs never contain email addresses or raw submitted identifiers."""

    def test_register_logs_user_id_only(self, client, caplog):
        import logging

        with caplog.at_level(logging.INFO, logger='expenseflow'):
            resp = client.post(
                '/register',
                data={
                    'username': 'priv_user',
                    'email': 'priv_secret@example.com',
                    'password': 'password123',
                    'confirm_password': 'password123',
                },
                follow_redirects=False,
            )
        assert resp.status_code == 302
        created = User.query.filter_by(username='priv_user').first()
        assert created is not None
        assert f'New user registered: id={created.id}' in caplog.text
        assert 'priv_secret@example.com' not in caplog.text
        assert 'priv_user' not in caplog.text

    def test_login_and_logout_never_log_emails_or_submitted_identifiers(
        self, client, user, caplog
    ):
        import logging

        unknown_ident = 'mistyped_secret_identifier@example.com'
        with caplog.at_level(logging.INFO, logger='expenseflow'):
            client.post(
                '/login',
                data={'username': unknown_ident, 'password': 'wrong'},
                follow_redirects=False,
            )
            client.post(
                '/login',
                data={'username': user.email, 'password': 'wrong'},
                follow_redirects=False,
            )
            client.post(
                '/login',
                data={'username': user.email, 'password': 'password123'},
                follow_redirects=False,
            )
            client.get('/logout', follow_redirects=False)

        assert 'Login attempt for unknown user' in caplog.text
        assert f'Wrong password for user: id={user.id}' in caplog.text
        assert f'User logged in: id={user.id}' in caplog.text
        assert f'User logged out: id={user.id}' in caplog.text
        assert unknown_ident not in caplog.text
        assert user.email not in caplog.text
        assert user.username not in caplog.text


class TestDatabaseConfig:
    """Tests for PostgreSQL URI normalization, engine options, and test DB override."""

    @pytest.mark.parametrize(
        'raw_uri,expected_uri',
        [
            ('postgres://u:p@localhost:5432/expenseflow', 'postgresql+psycopg://u:p@localhost:5432/expenseflow'),
            ('postgresql://u:p@localhost:5432/expenseflow', 'postgresql+psycopg://u:p@localhost:5432/expenseflow'),
            ('  postgresql://u:p@db:5432/app  ', 'postgresql+psycopg://u:p@db:5432/app'),
            ('postgresql+psycopg://u:p@localhost:5432/app', 'postgresql+psycopg://u:p@localhost:5432/app'),
            ('sqlite:///expenses.db', 'sqlite:///expenses.db'),
        ],
    )
    def test_normalize_database_uri_rewrites_postgres_schemes(self, raw_uri, expected_uri):
        """Legacy postgres:// and bare postgresql:// URIs must normalize to postgresql+psycopg://."""
        from app import normalize_database_uri

        assert normalize_database_uri(raw_uri) == expected_uri

    def test_postgres_uri_sets_pool_pre_ping_and_normalizes_scheme(self, monkeypatch):
        """Production PostgreSQL config must normalize URI and enable pool_pre_ping even without psycopg installed."""
        monkeypatch.setenv('EXPENSEFLOW_SECRET_KEY', 'prod-secret-key-with-at-least-32-chars!!')
        monkeypatch.setenv('EXPENSEFLOW_DATABASE_URI', 'postgres://user:pass@db.internal:5432/expenseflow')
        monkeypatch.setattr(db, 'init_app', lambda _app: None)
        monkeypatch.setattr(db, 'create_all', lambda: None)

        pg_app = create_app('production')
        assert pg_app.config['SQLALCHEMY_DATABASE_URI'] == 'postgresql+psycopg://user:pass@db.internal:5432/expenseflow'
        assert pg_app.config.get('SQLALCHEMY_ENGINE_OPTIONS', {}).get('pool_pre_ping') is True

    def test_postgres_uri_loads_psycopg_dialect_when_installed(self, monkeypatch):
        """When optional psycopg is installed, create_app builds a psycopg-backed SQLAlchemy engine."""
        pytest.importorskip('psycopg')
        monkeypatch.setenv('EXPENSEFLOW_SECRET_KEY', 'prod-secret-key-with-at-least-32-chars!!')
        monkeypatch.setenv('EXPENSEFLOW_DATABASE_URI', 'postgres://user:pass@db.internal:5432/expenseflow')
        monkeypatch.setattr(db, 'create_all', lambda: None)

        pg_app = create_app('production')
        try:
            with pg_app.app_context():
                assert db.engine.dialect.driver == 'psycopg'
        finally:
            with pg_app.app_context():
                db.engine.dispose()

    def test_testing_mode_accepts_explicit_database_uri_and_ignores_prod_env(self, monkeypatch, tmp_path):
        """Testing mode keeps ignoring EXPENSEFLOW_DATABASE_URI while allowing explicit test DB override."""
        monkeypatch.setenv('EXPENSEFLOW_DATABASE_URI', 'postgres://should:not@be-used:5432/prod')

        default_test_app = create_app('testing')
        assert default_test_app.config['SQLALCHEMY_DATABASE_URI'] == 'sqlite:///:memory:'

        override_file = tmp_path / 'override_test.db'
        override_uri = f"sqlite:///{override_file.as_posix()}"
        override_app = create_app('testing', database_uri=override_uri)
        try:
            assert override_app.config['SQLALCHEMY_DATABASE_URI'] == override_uri
            with override_app.app_context():
                db.create_all()
                assert override_file.exists()
        finally:
            with override_app.app_context():
                db.engine.dispose()


class TestDependencyLockfiles:
    """Tests ensuring universal lockfiles exist, pin exact versions, and keep psycopg out of base installs."""

    @staticmethod
    def _package_lines(filename):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        lines = []
        for raw in (root / filename).read_text(encoding='utf-8').splitlines():
            stripped = raw.strip()
            if not stripped or stripped.startswith('#') or stripped.startswith('-'):
                continue
            lines.append(stripped)
        return lines

    def test_lockfiles_and_direct_inputs_exist(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        for name in (
            'requirements.in',
            'requirements.lock',
            'requirements-postgres.in',
            'requirements-postgres.lock',
        ):
            assert (root / name).is_file(), f'Missing dependency file: {name}'

    def test_base_lockfile_excludes_psycopg_and_pins_all_packages(self):
        base_lines = self._package_lines('requirements.lock')
        assert base_lines, 'requirements.lock must not be empty'
        for line in base_lines:
            pkg_spec = line.split(';', 1)[0].strip()
            assert '==' in pkg_spec, f'Unpinned requirement in requirements.lock: {line}'

        for fname in ('requirements.in', 'requirements.lock', 'requirements.txt'):
            joined = '\n'.join(self._package_lines(fname)).lower()
            assert 'psycopg' not in joined, f'psycopg must stay out of {fname}'

    def test_postgres_lockfile_pins_psycopg(self):
        pg_lines = self._package_lines('requirements-postgres.lock')
        assert pg_lines, 'requirements-postgres.lock must not be empty'
        names = set()
        for line in pg_lines:
            pkg_spec = line.split(';', 1)[0].strip()
            assert '==' in pkg_spec, f'Unpinned requirement in requirements-postgres.lock: {line}'
            names.add(pkg_spec.split('==', 1)[0].lower())
        assert 'psycopg' in names
        assert 'psycopg-binary' in names


class TestExpenseDateColumnAndQueries:
    """Tests ensuring Expense.date is SQL DATE and month filtering uses calendar date ranges."""

    def test_expense_date_column_is_sql_date_and_month_range_handles_leap_year(self, auth_client, user):
        from datetime import date as py_date
        import sqlalchemy as sa
        from models import Expense
        from utils import get_monthly_spending, month_date_range

        assert isinstance(Expense.__table__.c.date.type, sa.Date)
        assert month_date_range('2024-02') == (py_date(2024, 2, 1), py_date(2024, 3, 1))
        assert month_date_range('2026-12') == (py_date(2026, 12, 1), py_date(2027, 1, 1))

        db.session.add(Expense(user_id=user.id, date=py_date(2024, 2, 29), category='Food', amount_paise=10_000, payment_method='UPI'))
        db.session.add(Expense(user_id=user.id, date=py_date(2024, 3, 1), category='Food', amount_paise=5_000, payment_method='UPI'))
        db.session.commit()

        assert get_monthly_spending(user.id, '2024-02') == 10_000
        assert get_monthly_spending(user.id, '2024-03') == 5_000

        assert auth_client.get('/analytics?month=2024-02').status_code == 200
        assert auth_client.get('/export/pdf?month=2024-02').status_code == 200
        assert auth_client.get('/view').status_code == 200
        assert auth_client.get('/dashboard').status_code == 200


class TestMoneyPaiseAndDecimalParsing:
    """Tests ensuring BigInteger paise storage, Decimal HALF_UP parsing, and rupee formatting."""

    def test_money_columns_use_biginteger_paise(self):
        import sqlalchemy as sa
        from models import Budget, Expense, User

        assert isinstance(Expense.__table__.c.amount_paise.type, sa.BigInteger)
        assert not hasattr(Expense.__table__.c, 'amount')
        assert isinstance(Budget.__table__.c.amount_paise.type, sa.BigInteger)
        assert not hasattr(Budget.__table__.c, 'amount')
        assert isinstance(User.__table__.c.recurring_budget_paise.type, sa.BigInteger)
        assert not hasattr(User.__table__.c, 'recurring_budget')

    def test_decimal_input_parsing_half_up_and_strict_rejections(self):
        from utils import parse_rupees_to_paise

        assert parse_rupees_to_paise('0.10') == (10, None)
        assert parse_rupees_to_paise('0.30') == (30, None)
        assert parse_rupees_to_paise('19.99') == (1999, None)
        assert parse_rupees_to_paise('10.125') == (1013, None)
        assert parse_rupees_to_paise('0.005') == (1, None)
        assert parse_rupees_to_paise('.5') == (50, None)
        assert parse_rupees_to_paise('0.004') == (None, 'non_positive')
        assert parse_rupees_to_paise('0') == (None, 'non_positive')
        assert parse_rupees_to_paise('-12.34') == (None, 'non_positive')
        for bad in ('', '   ', 'abc', 'nan', 'NaN', 'inf', '-inf', '1_000', '١٠٠', '1,000', '1e5'):
            val, err = parse_rupees_to_paise(bad)
            assert val is None and err in {'empty', 'invalid'}

    def test_exact_paise_arithmetic_avoids_float_drift_and_supports_bigint_budgets(
        self, auth_client, user
    ):
        from datetime import date as py_date
        from models import Budget, Expense
        from utils import format_paise_as_rupees, get_monthly_spending

        auth_client.post('/add', data={
            'date': '2026-07-09', 'category': 'Food',
            'amount': '0.10', 'description': 'One', 'payment_method': 'UPI',
        }, follow_redirects=True)
        auth_client.post('/add', data={
            'date': '2026-07-09', 'category': 'Food',
            'amount': '0.20', 'description': 'Two', 'payment_method': 'UPI',
        }, follow_redirects=True)
        assert get_monthly_spending(user.id, '2026-07') == 30

        # BigInteger > 32-bit int max (2,147,483,647 paise): ₹50,000,000.00 = 5,000,000,000 paise
        resp_big = auth_client.post(
            '/set_budget',
            data={'month': '07', 'year': '2026', 'budget': '50000000.00', 'recurring': '1'},
            follow_redirects=True,
        )
        assert resp_big.status_code == 200
        db.session.expire_all()
        assert Budget.query.filter_by(user_id=user.id, year_month='2026-07').one().amount_paise == 5_000_000_000
        assert db.session.get(User, user.id).recurring_budget_paise == 5_000_000_000

        # Display formatting back to rupees
        assert format_paise_as_rupees(30) == '₹0.30'
        assert format_paise_as_rupees(123456) == '₹1,234.56'
        assert format_paise_as_rupees(-5000) == '-₹50.00'

        # Views render rupees (never raw paise like 5000000000 or 9876)
        db.session.add(Expense(
            user_id=user.id,
            date=py_date(2026, 7, 10),
            category='Shopping',
            amount_paise=9876,
            description='ExactPaiseItem',
            payment_method='Card',
        ))
        db.session.commit()

        view_html = auth_client.get('/view').data.decode('utf-8')
        assert '₹98.76' in view_html
        assert '9876' not in view_html

        dash_html = auth_client.get('/dashboard').data.decode('utf-8')
        assert '₹98.76' in dash_html

        analytics_html = auth_client.get('/analytics?month=2026-07').data.decode('utf-8')
        assert '₹98.76' in analytics_html

        exp = Expense.query.filter_by(user_id=user.id, description='ExactPaiseItem').one()
        edit_html = auth_client.get(f'/edit/{exp.id}').data.decode('utf-8')
        assert 'value="98.76"' in edit_html

        budget_html = auth_client.get('/set_budget').data.decode('utf-8')
        assert '50000000.00' in budget_html
        assert '5000000000' not in budget_html

    @pytest.mark.parametrize('bad_amount', ['abc', 'nan', 'inf', '1_000', '١٠٠', '0.004', '10000001'])
    def test_add_and_edit_expense_reject_invalid_or_oversized_decimal_amounts(
        self, auth_client, user, bad_amount
    ):
        from models import Expense

        resp_add = auth_client.post('/add', data={
            'date': '2026-07-09', 'category': 'Food',
            'amount': bad_amount, 'description': 'bad', 'payment_method': 'Cash',
        }, follow_redirects=True)
        assert resp_add.status_code == 200
        assert Expense.query.filter_by(user_id=user.id).count() == 0

        valid = Expense(
            user_id=user.id,
            date=__import__('datetime').date(2026, 7, 9),
            category='Food',
            amount_paise=5000,
            description='ok',
            payment_method='Cash',
        )
        db.session.add(valid)
        db.session.commit()

        resp_edit = auth_client.post(f'/edit/{valid.id}', data={
            'date': '2026-07-09', 'category': 'Food',
            'amount': bad_amount, 'description': 'still-ok', 'payment_method': 'Cash',
        }, follow_redirects=True)
        assert resp_edit.status_code == 200
        db.session.expire_all()
        assert db.session.get(Expense, valid.id).amount_paise == 5000


class TestDatabaseConstraintsAndForeignKeys:
    """Tests for M5 CHECK, NOT NULL, ON DELETE CASCADE, and SQLite PRAGMA foreign_keys=ON."""

    def test_sqlite_pragma_foreign_keys_enabled_and_rejects_orphan_fk(self, app):
        from datetime import date as py_date
        import sqlalchemy as sa
        from sqlalchemy.exc import IntegrityError
        from models import Expense

        with app.app_context():
            if db.engine.dialect.name == 'sqlite':
                assert db.session.execute(sa.text('PRAGMA foreign_keys')).scalar_one() == 1

            db.session.add(Expense(
                user_id=999_999,
                date=py_date(2026, 7, 9),
                category='Food',
                amount_paise=1000,
                payment_method='Cash',
            ))
            with pytest.raises(IntegrityError):
                db.session.commit()
            db.session.rollback()

    def test_on_delete_cascade_deletes_user_children_at_db_level(self, app, user):
        from datetime import date as py_date
        import sqlalchemy as sa
        from models import Budget, Expense

        with app.app_context():
            db.session.add(Expense(
                user_id=user.id,
                date=py_date(2026, 7, 9),
                category='Food',
                amount_paise=2500,
                payment_method='UPI',
            ))
            db.session.add(Budget(user_id=user.id, year_month='2026-07', amount_paise=500_000))
            db.session.commit()

            # Bypass ORM cascade to verify database-level ON DELETE CASCADE
            db.session.execute(sa.text('DELETE FROM "user" WHERE id = :uid'), {'uid': user.id})
            db.session.commit()

            assert Expense.query.filter_by(user_id=user.id).count() == 0
            assert Budget.query.filter_by(user_id=user.id).count() == 0

    @pytest.mark.parametrize('bad_paise', [0, -1, -5000])
    def test_db_check_constraints_reject_non_positive_amounts(self, app, user, bad_paise):
        import sqlalchemy as sa
        from sqlalchemy.exc import IntegrityError

        with app.app_context():
            with pytest.raises(IntegrityError):
                db.session.execute(
                    sa.text(
                        """INSERT INTO expense (user_id, date, category, amount_paise, payment_method, created_at)
                           VALUES (:uid, '2026-07-09', 'Food', :amt, 'Cash', CURRENT_TIMESTAMP)"""
                    ),
                    {'uid': user.id, 'amt': bad_paise},
                )
                db.session.commit()
            db.session.rollback()

            with pytest.raises(IntegrityError):
                db.session.execute(
                    sa.text(
                        """INSERT INTO budget (user_id, year_month, amount_paise)
                           VALUES (:uid, '2026-07', :amt)"""
                    ),
                    {'uid': user.id, 'amt': bad_paise},
                )
                db.session.commit()
            db.session.rollback()

            with pytest.raises(IntegrityError):
                db.session.execute(
                    sa.text('UPDATE "user" SET recurring_budget_paise = :amt WHERE id = :uid'),
                    {'uid': user.id, 'amt': bad_paise},
                )
                db.session.commit()
            db.session.rollback()

    def test_db_not_null_constraints_tightened_on_user_and_expense(self, app, user):
        import sqlalchemy as sa
        from sqlalchemy.exc import IntegrityError
        from models import Expense

        assert User.__table__.c.registration_date.nullable is False
        assert User.__table__.c.avatar.nullable is False
        assert Expense.__table__.c.payment_method.nullable is False
        assert Expense.__table__.c.created_at.nullable is False

        with app.app_context():
            with pytest.raises(IntegrityError):
                db.session.execute(
                    sa.text(
                        """INSERT INTO "user" (username, email, password_hash, registration_date, avatar)
                           VALUES ('nullreg', 'nullreg@example.com', 'h', NULL, 'avatar_1')"""
                    )
                )
                db.session.commit()
            db.session.rollback()

            with pytest.raises(IntegrityError):
                db.session.execute(
                    sa.text(
                        """INSERT INTO expense (user_id, date, category, amount_paise, payment_method, created_at)
                           VALUES (:uid, '2026-07-09', 'Food', 1000, NULL, CURRENT_TIMESTAMP)"""
                    ),
                    {'uid': user.id},
                )
                db.session.commit()
            db.session.rollback()


class TestCaseInsensitiveAuthAndRollbackHygiene:
    """Tests for lower(username)/lower(email) functional unique indexes, case-insensitive auth, and session rollbacks."""

    def test_register_rejects_case_insensitive_duplicate_username_and_email(self, client, user):
        resp_u = client.post(
            '/register',
            data={
                'username': 'ALICE',
                'email': 'new_alice@test.com',
                'password': 'password123',
                'confirm_password': 'password123',
            },
            follow_redirects=True,
        )
        assert resp_u.status_code == 200
        assert b'Username already exists' in resp_u.data
        assert User.query.count() == 1

        resp_e = client.post(
            '/register',
            data={
                'username': 'alice_two',
                'email': 'ALICE@TEST.COM',
                'password': 'password123',
                'confirm_password': 'password123',
            },
            follow_redirects=True,
        )
        assert resp_e.status_code == 200
        assert b'Email already exists' in resp_e.data
        assert User.query.count() == 1

    def test_login_accepts_case_insensitive_username_and_email(self, client, user):
        for identifier in ('ALICE', 'Alice@Test.COM'):
            client.get('/logout', follow_redirects=False)
            resp = client.post(
                '/login',
                data={'username': identifier, 'password': 'password123'},
                follow_redirects=False,
            )
            assert resp.status_code == 302
            assert resp.headers['Location'].endswith('/dashboard')

    def test_edit_profile_case_insensitive_uniqueness_and_self_recasing(
        self, auth_client, user, user2
    ):
        resp_dup_u = auth_client.post(
            '/edit_profile',
            data={'username': 'BOB', 'email': user.email},
            follow_redirects=True,
        )
        assert b'Username already exists' in resp_dup_u.data

        resp_dup_e = auth_client.post(
            '/edit_profile',
            data={
                'username': user.username,
                'email': 'BOB@TEST.COM',
                'current_password': 'password123',
            },
            follow_redirects=True,
        )
        assert b'Email already in use' in resp_dup_e.data

        resp_self = auth_client.post(
            '/edit_profile',
            data={
                'username': 'Alice',
                'email': 'Alice@Test.com',
                'current_password': 'password123',
            },
            follow_redirects=True,
        )
        assert resp_self.status_code == 200
        db.session.expire_all()
        refreshed = db.session.get(User, user.id)
        assert refreshed.username == 'Alice'
        assert refreshed.email == 'Alice@Test.com'

    def test_functional_unique_indexes_block_case_duplicates_via_raw_sql(self, app, user):
        import sqlalchemy as sa
        from sqlalchemy.exc import IntegrityError

        with app.app_context():
            with pytest.raises(IntegrityError):
                db.session.execute(
                    sa.text(
                        """INSERT INTO "user" (username, email, password_hash, registration_date, avatar)
                           VALUES ('ALICE', 'other@test.com', 'h', CURRENT_TIMESTAMP, 'avatar_1')"""
                    )
                )
                db.session.commit()
            db.session.rollback()

            with pytest.raises(IntegrityError):
                db.session.execute(
                    sa.text(
                        """INSERT INTO "user" (username, email, password_hash, registration_date, avatar)
                           VALUES ('otheruser', 'ALICE@TEST.COM', 'h', CURRENT_TIMESTAMP, 'avatar_1')"""
                    )
                )
                db.session.commit()
            db.session.rollback()
            assert User.query.count() == 1

    def test_write_routes_rollback_cleanly_on_commit_error(self, client, auth_client, user, monkeypatch):
        from datetime import date as py_date
        from sqlalchemy.exc import IntegrityError
        from models import Expense

        rollback_calls = []
        orig_rollback = db.session.rollback

        def spy_rollback():
            rollback_calls.append(True)
            return orig_rollback()

        def failing_commit():
            raise IntegrityError('COMMIT', {}, Exception('simulated constraint failure'))

        exp = Expense(
            user_id=user.id,
            date=py_date(2026, 7, 9),
            category='Food',
            amount_paise=5000,
            payment_method='Cash',
        )
        db.session.add(exp)
        db.session.commit()

        monkeypatch.setattr(db.session, 'rollback', spy_rollback)
        monkeypatch.setattr(db.session, 'commit', failing_commit)

        r_reg = client.post(
            '/register',
            data={
                'username': 'race_user',
                'email': 'race@example.com',
                'password': 'password123',
                'confirm_password': 'password123',
            },
            follow_redirects=True,
        )
        r_add = auth_client.post(
            '/add',
            data={
                'date': '2026-07-09',
                'category': 'Food',
                'amount': '50',
                'payment_method': 'Cash',
            },
            follow_redirects=True,
        )
        r_edit = auth_client.post(
            f'/edit/{exp.id}',
            data={
                'date': '2026-07-09',
                'category': 'Food',
                'amount': '60',
                'payment_method': 'Cash',
            },
            follow_redirects=True,
        )
        r_del = auth_client.post(f'/delete/{exp.id}', follow_redirects=True)
        r_bud = auth_client.post(
            '/set_budget',
            data={'month': '07', 'year': '2026', 'budget': '5000'},
            follow_redirects=True,
        )

        for resp in (r_reg, r_add, r_edit, r_del, r_bud):
            assert resp.status_code == 200
        assert len(rollback_calls) == 5
        assert db.session.query(User).count() == 1


class TestBudgetFlashAndTemplateRegressions:
    """Regression tests for budget flash-after-commit, exact-100% copy, and template hygiene."""

    def test_set_budget_does_not_flash_success_when_commit_fails(self, auth_client, monkeypatch):
        from sqlalchemy.exc import OperationalError
        import blueprints.budget as budget_mod

        def _fail_commit():
            db.session.rollback()
            return OperationalError('stmt', {}, Exception('boom'))

        monkeypatch.setattr(budget_mod, 'commit_session', _fail_commit)
        resp = auth_client.post(
            '/set_budget',
            data={'month': '08', 'year': '2026', 'budget': '5000'},
            follow_redirects=True,
        )
        html = resp.data.decode('utf-8')
        assert resp.status_code == 200
        assert 'Unable to save budget right now.' in html
        assert 'updated successfully!' not in html

    def test_add_expense_exact_100_pct_budget_shows_zero_remaining(self, auth_client, user):
        from datetime import datetime
        from models import Budget, Expense

        today = datetime.now().date()
        ym = today.strftime('%Y-%m')
        db.session.add(Budget(user_id=user.id, year_month=ym, amount_paise=200_000))
        db.session.add(Expense(
            user_id=user.id,
            date=today,
            category='Food',
            amount_paise=200_000,
            description='Exact budget hit',
            payment_method='UPI',
        ))
        db.session.commit()

        html = auth_client.get('/add').data.decode('utf-8')
        assert 'remaining of ₹2,000' in html
        assert 'over budget' not in html

    def test_dashboard_warning_banner_avoids_hardcoded_light_bg(self, auth_client, user):
        from datetime import datetime
        from models import Budget, Expense

        today = datetime.now().date()
        ym = today.strftime('%Y-%m')
        db.session.add(Budget(user_id=user.id, year_month=ym, amount_paise=200_000))
        db.session.add(Expense(
            user_id=user.id,
            date=today,
            category='Food',
            amount_paise=185_000,  # 92.5% -> warning banner
            description='Near budget',
            payment_method='UPI',
        ))
        db.session.commit()

        html = auth_client.get('/dashboard').data.decode('utf-8')
        assert 'ef-budget-warn' in html
        assert '#FFFBEB' not in html

    def test_analytics_trend_banner_has_no_space_before_period(self, auth_client, user):
        import re
        from datetime import date as py_date
        from models import Expense

        db.session.add(Expense(user_id=user.id, date=py_date(2026, 7, 5), category='Food', amount_paise=400_000, payment_method='UPI'))
        db.session.add(Expense(user_id=user.id, date=py_date(2026, 8, 5), category='Food', amount_paise=185_000, payment_method='UPI'))
        db.session.commit()

        html = auth_client.get('/analytics?month=2026-08').data.decode('utf-8')
        match = re.search(r'<p class="fw-bold mb-1"[^>]*>(.*?)</p>', html, re.S)
        assert match
        text = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', match.group(1))).strip()
        assert text.endswith('than last month.')
        assert ' .' not in text

    def test_landing_page_has_no_dead_hash_links_or_income_claim(self, client):
        html = client.get('/').data.decode('utf-8')
        assert 'href="#"' not in html
        assert 'income and expenses' not in html.lower()
        assert 'MIT License' in html
