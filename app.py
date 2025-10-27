from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager, UserMixin, login_user, logout_user,
    current_user, login_required
)
from datetime import datetime
import random, string, os

app = Flask(__name__)
app.config['SECRET_KEY'] = 'assignmate-secret'
# keep using classroom.db in your project folder
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///classroom.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

login_manager = LoginManager(app)
login_manager.login_view = 'login'



class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(10), nullable=False)  # 'student' or 'teacher'


class Subject(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    join_code = db.Column(db.String(12), unique=True, nullable=False)
    teacher_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    # teacher relationship (one teacher -> many subjects), keep default backref name 'subjects'
    teacher = db.relationship('User', backref='subjects')


class Enrollment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    subject_id = db.Column(db.Integer, db.ForeignKey('subject.id'))


class Assignment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    due_date = db.Column(db.DateTime, nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey('subject.id'))
    # relationship so assignment.subject works in templates if needed
    subject = db.relationship('Subject', backref='assignments')


class Submission(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(db.Integer, db.ForeignKey('assignment.id'))
    student_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    content = db.Column(db.Text)
    submitted_at = db.Column(db.DateTime)
    is_late = db.Column(db.Boolean, default=False)

    # relationships to make template access easy: submission.student.username, submission.assignment.title
    student = db.relationship('User', backref='submissions', foreign_keys=[student_id])
    assignment = db.relationship('Assignment', backref='submissions', foreign_keys=[assignment_id])


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))



def gen_code(name: str = '') -> str:
    """Generate a friendly unique join code based on name + randomness."""
    base = ''.join(ch.upper() for ch in (name or '') if ch.isalnum())[:3] or "SUB"
    rand = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5))
    return f"{base}-{rand}"


def parse_due_date(s: str) -> datetime:
    """Try common formats for due date input."""
    try:
        # allow ISO datetime like '2025-10-25T23:59'
        return datetime.fromisoformat(s)
    except Exception:
        try:
            # allow 'YYYY-MM-DD'
            return datetime.strptime(s, '%Y-%m-%d')
        except Exception:
            # fallback: now (shouldn't happen if front-end supplies valid)
            return datetime.utcnow()



@app.route('/')
def index():
    return render_template('index.html')



@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        uname = request.form.get('username', '').strip()
        pwd = request.form.get('password', '')
        role = request.form.get('role', '')
        user = User.query.filter_by(username=uname, password=pwd, role=role).first()
        if user:
            login_user(user)
            flash('Welcome back!', 'success')
            return redirect(url_for('dashboard'))
        flash('Invalid credentials. Try again.', 'danger')
    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        uname = request.form.get('username', '').strip()
        pwd = request.form.get('password', '')
        role = request.form.get('role', '')
        if not uname or not pwd or role not in ('student', 'teacher'):
            flash('Fill all fields correctly.', 'warning')
            return redirect(url_for('register'))
        if User.query.filter_by(username=uname).first():
            flash('Username already exists!', 'danger')
            return redirect(url_for('register'))
        u = User(username=uname, password=pwd, role=role)
        db.session.add(u)
        db.session.commit()
        flash('Account created — please login.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out.', 'info')
    return redirect(url_for('index'))



@app.route('/dashboard')
@login_required
def dashboard():
    # teacher sees their single subject (app requirement = 1 teacher -> 1 subject)
    if current_user.role == 'teacher':
        subject = Subject.query.filter_by(teacher_id=current_user.id).first()
        if not subject:
            # show create subject page (template should display form)
            return render_template('create_subject.html')
        assignments = Assignment.query.filter_by(subject_id=subject.id).order_by(Assignment.due_date).all()
        # teacher wants to see submissions for their subject — we can fetch submission objects
        submissions = Submission.query.join(Assignment).filter(Assignment.subject_id == subject.id).order_by(Submission.submitted_at.desc()).all()
        return render_template('teacher.html', subject=subject, assignments=assignments, submissions=submissions)

    # student dashboard: joined subjects + assignments sorted by due date
    if current_user.role == 'student':
        enrollments = Enrollment.query.filter_by(student_id=current_user.id).all()
        subject_ids = [e.subject_id for e in enrollments]
        subjects = Subject.query.filter(Subject.id.in_(subject_ids)).all() if subject_ids else []
        assignments = []
        if subject_ids:
            assignments = Assignment.query.filter(Assignment.subject_id.in_(subject_ids)).order_by(Assignment.due_date).all()
        # student's submissions and quick lookup set
        subs = Submission.query.filter_by(student_id=current_user.id).all()
        submitted_ids = {s.assignment_id for s in subs}
        return render_template('student.html', subjects=subjects, assignments=assignments, submissions=subs, submitted_ids=submitted_ids)

    flash('Unknown role.', 'danger')
    return redirect(url_for('logout'))


@app.route('/create_subject', methods=['POST'])
@login_required
def create_subject():
    if current_user.role != 'teacher':
        flash('Only teachers can create subjects.', 'warning')
        return redirect(url_for('dashboard'))
    existing = Subject.query.filter_by(teacher_id=current_user.id).first()
    if existing:
        flash('You already have a subject.', 'info')
        return redirect(url_for('dashboard'))
    name = request.form.get('name', '').strip()
    if not name:
        flash('Provide a subject name.', 'warning')
        return redirect(url_for('dashboard'))
    code = gen_code(name)
    s = Subject(name=name, join_code=code, teacher_id=current_user.id)
    db.session.add(s)
    db.session.commit()
    flash(f"Subject '{name}' created (code: {code})", 'success')
    return redirect(url_for('dashboard'))



@app.route('/create_assignment', methods=['GET', 'POST'])
@login_required
def create_assignment():
    if current_user.role != 'teacher':
        return redirect(url_for('dashboard'))
    subject = Subject.query.filter_by(teacher_id=current_user.id).first()
    if not subject:
        flash('Create a subject first.', 'warning')
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        desc = request.form.get('description', '').strip()
        due_raw = request.form.get('due_date', '').strip()
        if not title or not due_raw:
            flash('Provide title and due date.', 'warning')
            return redirect(url_for('create_assignment'))
        due = parse_due_date(due_raw)
        a = Assignment(title=title, description=desc, due_date=due, subject_id=subject.id)
        db.session.add(a)
        db.session.commit()
        flash('Assignment created!', 'success')
        return redirect(url_for('dashboard'))
    return render_template('create_assignment.html', subject=subject)



@app.route('/subject/<int:subject_id>')
@login_required
def subject_page(subject_id):
    subject = Subject.query.get_or_404(subject_id)
    # permission: allow teacher who owns it, or students who enrolled
    if current_user.role == 'teacher' and subject.teacher_id != current_user.id:
        flash('Not your subject.', 'danger'); return redirect(url_for('dashboard'))
    if current_user.role == 'student':
        enrolled = Enrollment.query.filter_by(student_id=current_user.id, subject_id=subject.id).first()
        if not enrolled:
            flash('Join the subject to view it.', 'warning'); return redirect(url_for('dashboard'))
    assignments = Assignment.query.filter_by(subject_id=subject.id).order_by(Assignment.due_date).all()
    return render_template('subject.html', subject=subject, assignments=assignments)



@app.route('/join', methods=['POST'])
@login_required
def join():
    if current_user.role != 'student':
        flash('Only students can join subjects.', 'warning')
        return redirect(url_for('dashboard'))
    code = request.form.get('code', '').strip()
    subject = Subject.query.filter_by(join_code=code).first()
    if not subject:
        flash('Invalid subject code.', 'danger'); return redirect(url_for('dashboard'))
    already = Enrollment.query.filter_by(student_id=current_user.id, subject_id=subject.id).first()
    if already:
        flash('Already joined.', 'info'); return redirect(url_for('dashboard'))
    e = Enrollment(student_id=current_user.id, subject_id=subject.id)
    db.session.add(e)
    db.session.commit()
    flash(f'Joined {subject.name}!', 'success')
    return redirect(url_for('dashboard'))



@app.route('/submit/<int:assignment_id>', methods=['GET', 'POST'])
@login_required
def submit(assignment_id):
    if current_user.role != 'student':
        return redirect(url_for('dashboard'))
    assignment = Assignment.query.get_or_404(assignment_id)

    # check student enrolled in subject
    enrolled = Enrollment.query.filter_by(student_id=current_user.id, subject_id=assignment.subject_id).first()
    if not enrolled:
        flash('You must join the subject to submit.', 'warning'); return redirect(url_for('dashboard'))

    if request.method == 'POST':
        content = request.form.get('content', '').strip()
        if not content:
            flash('Submission cannot be empty.', 'warning'); return redirect(url_for('submit', assignment_id=assignment_id))
        now = datetime.utcnow()
        late = now > assignment.due_date
        existing = Submission.query.filter_by(assignment_id=assignment.id, student_id=current_user.id).first()
        if existing:
            existing.content = content
            existing.submitted_at = now
            existing.is_late = late
            flash('Submission updated.', 'info')
        else:
            s = Submission(assignment_id=assignment.id, student_id=current_user.id,
                           content=content, submitted_at=now, is_late=late)
            db.session.add(s)
            flash('Assignment submitted!', 'success')
        db.session.commit()
        return redirect(url_for('dashboard'))

    # GET: show submission form (if already submitted, show content in textarea)
    existing = Submission.query.filter_by(assignment_id=assignment.id, student_id=current_user.id).first()
    return render_template('submit.html', assignment=assignment, existing=existing)


@app.route('/view_submission/<int:assignment_id>')
@login_required
def view_submission(assignment_id):
    if current_user.role != 'student':
        return redirect(url_for('dashboard'))
    submission = Submission.query.filter_by(assignment_id=assignment_id, student_id=current_user.id).first()
    if not submission:
        flash("You haven't submitted this assignment.", 'warning')
        return redirect(url_for('dashboard'))
    assignment = Assignment.query.get_or_404(assignment_id)
    return render_template('view_submission.html', submission=submission, assignment=assignment)



@app.route('/teacher_submissions')
@login_required
def teacher_submissions():
    if current_user.role != 'teacher':
        return redirect(url_for('dashboard'))
    subject = Subject.query.filter_by(teacher_id=current_user.id).first()
    if not subject:
        flash('No subject found.', 'info'); return redirect(url_for('dashboard'))
    # fetch submissions for assignments of this subject
    submissions = Submission.query.join(Assignment).filter(Assignment.subject_id == subject.id).order_by(Submission.submitted_at.desc()).all()
    # because Submission has .student and .assignment relationships, templates can use s.student.username etc.
    return render_template('teacher_submissions.html', submissions=submissions)



@app.route('/planner')
@login_required
def planner():
    if current_user.role != 'student':
        flash('Planner is only for students.', 'warning'); return redirect(url_for('dashboard'))
    enrollments = Enrollment.query.filter_by(student_id=current_user.id).all()
    subject_ids = [e.subject_id for e in enrollments]
    assignments = Assignment.query.filter(Assignment.subject_id.in_(subject_ids)).order_by(Assignment.due_date).all() if subject_ids else []
    submissions = Submission.query.filter_by(student_id=current_user.id).all()
    submitted_ids = {s.assignment_id for s in submissions}
    # build planner_data optionally grouped by subject in template; here pass flat lists
    return render_template('planner.html', assignments=assignments, submitted_ids=submitted_ids)


# -------------------- APP START --------------------
if __name__ == '__main__':
    # ensure DB is created using the app context (avoids "working outside application context")
    with app.app_context():
        db.create_all()
    app.run(debug=True)
