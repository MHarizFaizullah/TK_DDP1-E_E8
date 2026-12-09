from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
from openpyxl import Workbook

from main import create_app
from settings import Config

ORIGIN = 'http://127.0.0.1:8000'
BASE = '/api/academic'


class AcademicTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Config(database=Path(self.temp.name) / 'test.sqlite3')
        self.app = create_app(self.config)
        self.client = TestClient(self.app, base_url=ORIGIN, follow_redirects=False)
        self.client.__enter__()
        self.auth = self.app.state.store
        for username, npm, role in [('admin','99999','mahasiswa'), ('asdos','88888','mahasiswa'), ('asdos2','77777','mahasiswa'), ('student','12345','mahasiswa'), ('student2','54321','mahasiswa'), ('staff','', 'staff')]:
            self.auth.login(dict(username=username,name=username,npm=npm,sso_role=role),3600)
        with self.auth.connect() as db:
            db.execute('INSERT INTO admins VALUES (?)', ('admin',))
        self.sign_in('admin')
        self.semester = self.call('POST', '/semesters', {'start_year':2026,'term':'ganjil'},201)['data']['id']
        self.cls = self.new_class('E')
        self.other = self.new_class('F')
        self.call('PUT', f'/classes/{self.cls}/asdos/asdos')
        self.call('PUT', f'/classes/{self.cls}/students/12345', {'npm':'12345','name':'Student'})
        self.call('PUT', f'/classes/{self.cls}/students/54321', {'npm':'54321','name':'Student Two'})
        self.quiz = self.call('POST', f'/classes/{self.cls}/quizzes', {'title':'Kuis 1','max_score':'20'},201)['data']['id']

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.temp.cleanup()

    def sign_in(self, username):
        with self.auth.connect() as db:
            identity = dict(db.execute('SELECT * FROM users WHERE username=?',(username,)).fetchone())
        token = self.auth.login(identity,3600)
        self.client.cookies.clear()
        self.client.cookies.set(self.config.cookie_name, token)
        self.csrf = self.auth.session(token)['csrf']

    def call(self, method, path, payload=None, expected=200, **kwargs):
        headers = {'X-CSRF-Token':self.csrf, 'Origin':ORIGIN}
        response = self.client.request(method, BASE+path, json=payload, headers=headers, **kwargs)
        self.assertEqual(response.status_code,expected,response.text)
        return response.json()

    def new_class(self, label, semester=None):
        return self.call('POST','/classes',dict(course_code='CSGE601020',semester_id=semester or self.semester,program_id='CS',label=label),201)['data']['id']

    def write_grade(self, score='17.5', version=0, npm='12345', expected=200):
        return self.call('PUT',f'/quizzes/{self.quiz}/grades/{npm}',dict(score=score,expected_version=version),expected)

    def publish(self, published=True, version=1, expected=200):
        return self.call('PUT', f'/quizzes/{self.quiz}/publication',dict(published=published,expected_version=version),expected)

    def test_catalogue_has_all_four_programs_and_source_variants(self):
        self.assertEqual({p['id'] for p in self.call('GET','/programs')['data']}, {'CS','IS','AI','CS_KKI'})
        for program_id, count in [('CS',70),('IS',60),('AI',46),('CS_KKI',25)]:
            records = self.call('GET',f'/courses?program_id={program_id}')['data']
            self.assertEqual(len(records),count)
            self.assertTrue(all(1 <= c['credits'] <= 30 for c in records))
        kki = self.call('GET','/courses?program_id=CS_KKI')['data']
        self.assertEqual(next(c for c in kki if c['code']=='CSGE601020')['name'], 'Foundations of Programming 1')

    def test_schema_and_seed_are_idempotent_and_preserve_admin_edits(self):
        self.call('PUT','/programs/CS/courses/CSGE601020',dict(name='DDP1 verified',credits=4,elective=False))
        self.app.state.academic.init()
        records = self.call('GET','/courses?program_id=CS')['data']
        self.assertEqual(next(c for c in records if c['code']=='CSGE601020')['name'],'DDP1 verified')
        self.assertEqual(len(self.call('GET','/classes')['data']),2)

    def test_duplicate_and_nonexistent_parents_rejected(self):
        self.call('POST','/semesters',dict(start_year=2026,term='ganjil'),409)
        payload = dict(course_code='CSGE601020',semester_id=self.semester,program_id='CS',label='E')
        self.call('POST','/classes',payload,409)
        self.call('POST','/classes',{**payload,'semester_id':999},404)
        self.call('POST','/classes',{**payload,'course_code':'UNKNOWN'},422)
        self.call('PUT',f'/classes/{self.cls}/asdos/unknown',expected=404)

    def test_admin_can_add_course_and_program_mapping(self):
        self.call('PUT','/courses/CUSTOM',dict(code='CUSTOM',name='New Course'))
        self.call('PUT','/programs/AI/courses/CUSTOM',dict(name='New Course',credits=3,elective=True))
        self.call('POST','/classes',dict(course_code='CUSTOM',semester_id=self.semester,program_id='AI',label='A'),201)

    def test_anonymous_and_csrf_are_rejected(self):
        self.client.cookies.clear()
        self.assertEqual(self.client.get(BASE+'/programs').status_code,401)
        self.sign_in('admin')
        self.assertEqual(self.client.post(BASE+'/semesters',json={'start_year':2027,'term':'genap'}).status_code,403)
        self.assertEqual(self.client.put(BASE+f'/quizzes/{self.quiz}/publication',json={'published':True,'expected_version':1},headers={'X-CSRF-Token':self.csrf,'Origin':'https://evil.test'}).status_code,403)

    def test_student_cannot_manage_rosters_assignments_or_quizzes(self):
        self.sign_in('student')
        self.call('GET',f'/classes/{self.cls}/students',expected=403)
        self.call('PUT',f'/classes/{self.cls}/asdos/student',expected=403)
        self.call('PUT',f'/classes/{self.cls}/students/11111',dict(npm='11111',name='Other'),403)
        self.call('POST',f'/classes/{self.cls}/quizzes',dict(title='bad',max_score='10'),403)
        self.write_grade(expected=403)
        self.publish(expected=403)
        self.call('GET','/users',expected=403)
        self.call('GET',f'/quizzes/{self.quiz}/grades/12345/history',expected=403)

    def test_asdos_is_scoped_to_class_and_semester_and_revoked_immediately(self):
        other_sem = self.call('POST','/semesters',dict(start_year=2026,term='genap'),201)['data']['id']
        next_sem_class = self.new_class('E',other_sem)
        kki_class = self.call('POST','/classes',dict(course_code='CSGE601020',semester_id=self.semester,program_id='CS_KKI',label='E'),201)['data']['id']
        self.sign_in('asdos')
        self.assertEqual([c['id'] for c in self.call('GET','/classes')['data']],[self.cls])
        for class_id in [self.other,next_sem_class,kki_class]:
            self.call('POST',f'/classes/{class_id}/quizzes',dict(title='forbidden',max_score='10'),403)
        self.write_grade()
        with self.auth.connect() as db:
            db.execute('DELETE FROM academic_assignments WHERE username=?',('asdos',))
        self.write_grade(version=1, expected=403)

    def test_legacy_course_assignment_does_not_grant_class_permissions(self):
        self.auth.set_asdos('student',['CSGE601020','DDP1-E'])
        self.sign_in('student')
        self.write_grade(expected=403)

    def test_admin_assigns_staff_without_trusting_sso_staff_role(self):
        self.sign_in('staff')
        self.assertEqual(self.call('GET', '/classes')['data'], [])
        self.write_grade(expected=403)
        self.sign_in('admin')
        self.call('PUT',f'/classes/{self.cls}/asdos/staff')
        self.sign_in('staff')
        self.assertEqual(self.client.get('/api/auth/me').json()['data']['class_ids'],[self.cls])
        self.write_grade()

    def test_unpublished_grades_hidden_and_published_grades_are_own_only(self):
        self.write_grade()
        self.sign_in('student')
        self.assertEqual(self.call('GET',f'/classes/{self.cls}/quizzes')['data'],[])
        self.call('GET',f'/quizzes/{self.quiz}/grades',expected=404)
        self.assertEqual(self.call('GET','/me/grades')['data'],[])
        self.sign_in('asdos')
        self.publish()
        self.sign_in('student')
        data = self.call('GET',f'/quizzes/{self.quiz}/grades')['data']
        self.assertEqual(len(data),1)
        self.assertEqual((data[0]['npm'],data[0]['score']),('12345','17.5'))
        self.assertEqual(len(self.call('GET','/me/grades')['data']),1)
        self.sign_in('student2')
        self.assertIsNone(self.call('GET','/me/grades')['data'][0]['score'])

    def test_zero_null_precision_and_range(self):
        self.write_grade('0')
        self.assertEqual(self.call('GET',f'/quizzes/{self.quiz}/grades')['data'][0]['score'],'0')
        self.write_grade(None,1)
        self.assertIsNone(self.call('GET',f'/quizzes/{self.quiz}/grades')['data'][0]['score'])
        for score in ['20.01','-1','0.001','NaN','Infinity','1000001']:
            self.write_grade(score,2,expected=422)
        self.write_grade('19.75',2)

    def test_invalid_quiz_maximum_is_rejected(self):
        for maximum in ['0','-1','0.001','NaN','Infinity','1000001']:
            self.call('POST',f'/classes/{self.cls}/quizzes',dict(title='Invalid',max_score=maximum),422)

    def test_non_roster_student_and_missing_quiz_rejected(self):
        self.write_grade(npm='11111',expected=404)
        self.call('PUT','/quizzes/99999/grades/12345',dict(score='1',expected_version=0),404)

    def test_concurrent_grade_and_publication_conflicts(self):
        self.sign_in('asdos')
        self.write_grade()
        self.write_grade('18',0,expected=409)
        self.publish()
        self.publish(False,1,409)
        self.assertEqual(len(self.call('GET',f'/quizzes/{self.quiz}/grades/12345/history')['data']),1)

    def test_post_publication_edits_have_history_and_unpublish_hides_values(self):
        self.write_grade()
        self.publish()
        self.sign_in('asdos')
        self.write_grade('18.25',1)
        history = self.call('GET',f'/quizzes/{self.quiz}/grades/12345/history')['data']
        self.assertEqual([(h['old_score'],h['new_score'],h['was_published']) for h in history],[(None,'17.5',0),('17.5','18.25',1)])
        self.assertEqual(history[-1]['changed_by'],'asdos')
        self.sign_in('student')
        self.assertEqual(self.call('GET','/me/grades')['data'][0]['score'],'18.25')
        self.sign_in('asdos')
        self.publish(False,2)
        self.sign_in('student')
        self.assertEqual(self.call('GET','/me/grades')['data'],[])

    def test_asdos_can_also_be_student_in_another_class(self):
        self.call('PUT',f'/classes/{self.other}/students/88888',dict(npm='88888',name='Asdos as student'))
        quiz = self.call('POST',f'/classes/{self.other}/quizzes',dict(title='Other quiz',max_score='100'),201)['data']['id']
        self.call('PUT',f'/quizzes/{quiz}/grades/88888',dict(score='85',expected_version=0))
        self.call('PUT',f'/quizzes/{quiz}/publication',dict(published=True,expected_version=1))
        self.sign_in('asdos')
        self.assertEqual(self.call('GET','/me/grades')['data'][0]['score'],'85')
        self.call('PUT',f'/quizzes/{quiz}/grades/88888',dict(score='99',expected_version=1),403)

    def test_self_grading_is_forbidden(self):
        self.call('PUT',f'/classes/{self.cls}/students/88888',dict(npm='88888',name='Asdos'))
        self.sign_in('asdos')
        self.write_grade(npm='88888',expected=403)

    def test_removal_revokes_access_without_destroying_grades(self):
        self.write_grade()
        self.publish()
        self.call('DELETE',f'/classes/{self.cls}/students/12345')
        self.sign_in('student')
        self.call('GET',f'/quizzes/{self.quiz}/grades',expected=403)
        self.assertEqual(self.call('GET','/me/grades')['data'],[])
        self.sign_in('admin')
        self.call('PUT',f'/classes/{self.cls}/students/12345',dict(npm='12345',name='Student'))
        self.sign_in('student')
        self.assertEqual(self.call('GET','/me/grades')['data'][0]['score'],'17.5')

    def test_ambiguous_npm_does_not_disclose_grades(self):
        self.publish()
        self.auth.login(dict(username='duplicate',name='Duplicate',npm='12345',sso_role='mahasiswa'),3600)
        self.sign_in('student')
        self.call('GET','/me/grades',expected=403)
        self.call('GET',f'/quizzes/{self.quiz}/grades',expected=403)

    def test_self_enrollment_uses_sso_adds_dashboard_class_and_respects_removal(self):
        path = f'/classes/{self.other}'
        self.call('PUT', path+'/registration', {'open': True})
        self.sign_in('student')
        catalogue = self.call('GET', f'/enrollment/classes?semester_id={self.semester}&program_id=CS&q=CSGE601020')['data']
        self.assertEqual([(c['id'], c['student_status']) for c in catalogue], [(self.other, 'available')])
        self.assertEqual(self.call('GET', f'/enrollment/classes?program_id=IS')['data'], [])
        self.call('GET', path, expected=403)
        self.assertEqual(self.client.put(BASE+path+'/enrollment').status_code, 403)
        for _ in range(2):
            self.assertEqual(self.call('PUT', path+'/enrollment')['data']['status'], 'enrolled')
        dashboard = {c['id']: c for c in self.call('GET', '/classes')['data']}
        self.assertFalse(dashboard[self.other]['can_manage'])
        self.call('GET', path+'/students', expected=403)
        self.sign_in('admin')
        self.assertEqual(self.call('GET', path+'/students')['data'], [{'npm': '12345', 'name': 'Student'}])
        self.call('DELETE', path+'/students/12345')
        self.sign_in('student')
        self.call('PUT', path+'/enrollment', expected=409)
        self.call('GET', path, expected=403)

    def test_closed_registration_and_ambiguous_identity_cannot_join(self):
        path = f'/classes/{self.other}'
        self.sign_in('student')
        self.call('PUT', path+'/enrollment', expected=409)
        self.call('PUT', path+'/asdos-application', expected=409)
        self.call('PUT', path+'/registration', {'open': True}, expected=403)
        self.sign_in('admin')
        self.call('PUT', path+'/registration', {'open': True})
        self.auth.login(dict(username='duplicate', name='Duplicate', npm='12345', sso_role='mahasiswa'), 3600)
        self.sign_in('student')
        self.call('PUT', path+'/enrollment', expected=403)
        self.call('PUT', path+'/asdos-application', expected=403)

    def test_asdos_approval_is_admin_only_class_scoped_and_revocable(self):
        path = f'/classes/{self.cls}'
        self.call('PUT', path+'/registration', {'open': True})
        self.sign_in('asdos2')
        application = self.call('PUT', path+'/asdos-application')['data']
        review = f"/asdos-applications/{application['id']}"
        self.assertEqual(application['status'], 'pending')
        self.assertEqual(self.call('PUT', path+'/asdos-application')['data'], application)
        self.assertEqual(self.call('GET', '/classes')['data'], [])
        self.call('GET', '/asdos-applications', expected=403)
        self.call('PUT', review, {'status': 'approved'}, expected=403)
        self.write_grade(expected=403)
        self.sign_in('admin')
        self.assertEqual(self.call('GET', '/asdos-applications')['data'][0]['username'], 'asdos2')
        self.call('PUT', path+'/registration', {'open': False})
        self.call('PUT', review, {'status': 'approved'})
        self.assertEqual(self.call('GET', '/asdos-applications')['data'], [])
        self.sign_in('asdos2')
        data = self.call('GET', '/classes')['data']
        self.assertEqual([(c['id'], c['can_manage']) for c in data], [(self.cls, True)])
        self.assertEqual(self.call('GET', '/me/asdos-applications')['data'][0]['status'], 'approved')
        self.write_grade()
        self.call('GET', f'/classes/{self.other}/students', expected=403)
        self.sign_in('admin')
        self.call('DELETE', path+'/asdos/asdos2')
        self.call('PUT', review, {'status': 'approved'}, expected=409)
        self.sign_in('asdos2')
        self.write_grade(version=1, expected=403)
        self.assertEqual(self.call('GET', '/me/asdos-applications')['data'][0]['status'], 'revoked')

    def import_file(self, content, filename='students.csv', expected=200):
        return self.call('POST',f'/classes/{self.cls}/students/import?filename={filename}',expected=expected,content=content)

    def test_csv_import_is_upsert_and_atomic(self):
        result = self.import_file(b'npm,name\n11111,New Student\n12345,Renamed\n')
        self.assertEqual(result['imported'],2)
        self.assertEqual(len(self.call('GET',f'/classes/{self.cls}/students')['data']),3)
        self.import_file(b'npm,name\n22222,Valid\nwrong,Invalid\n',expected=422)
        students = self.call('GET',f'/classes/{self.cls}/students')['data']
        self.assertNotIn('22222',[s['npm'] for s in students])
        self.import_file(b'npm;name\n33333;Semicolon\n')

    def test_invalid_imports_and_unauthorized_import(self):
        for content in [b'',b'name,npm\nA,11111',b'npm,name\n11111,A\n11111,B',b'npm,name\n',b'\xff']:
            self.import_file(content,expected=422)
        self.import_file(b'bad',filename='file.xlsx',expected=422)
        self.import_file(b'bad',filename='file.xls',expected=422)
        self.import_file(b'x'*(2*1024*1024+1),expected=413)
        self.sign_in('asdos')
        self.import_file(b'npm,name\n11111,A',expected=403)

    def test_xlsx_import_requires_text_npm_and_rejects_formulas(self):
        for npm, expected in [('0012345',200),(12345,422),('=12345',422)]:
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(['npm','name'])
            sheet.append([npm,'Excel Student'])
            buf = BytesIO()
            workbook.save(buf)
            workbook.close()
            self.import_file(buf.getvalue(),'students.xlsx',expected)

    def test_schema_has_foreign_keys_and_openapi_documents_csrf(self):
        with self.app.state.academic.transaction() as db:
            with self.assertRaises(Exception):
                db.execute('INSERT INTO academic_assignments VALUES (?,?)',(999,'asdos'))
        schema = self.client.get('/openapi.json').json()
        self.assertIn('CSRF',schema['components']['securitySchemes'])

    def test_user_search_is_case_insensitive(self):
        self.auth.login(dict(username='budi.ui', name='Budi Santoso', npm='22001', sso_role='mahasiswa'), 3600)
        self.sign_in('admin')
        by_user = self.call('GET', '/users?q=BUDI')['data']
        by_name = self.call('GET', '/users?q=SaNtOsO')['data']
        self.assertEqual([u['username'] for u in by_user], ['budi.ui'])
        self.assertEqual([u['username'] for u in by_name], ['budi.ui'])

    def test_staff_sso_role_with_npm_can_enroll_and_view_grades(self):
        self.call('PUT', f'/classes/{self.other}/registration', {'open': True})
        other_quiz = self.call('POST', f'/classes/{self.other}/quizzes', {'title': 'Kuis Staff Mhs', 'max_score': '50'}, 201)['data']['id']
        self.auth.login(dict(username='staff.mhs', name='Staff Mahasiswa', npm='2606887885', sso_role='staff'), 3600)
        self.sign_in('staff.mhs')
        profile = self.client.get('/api/auth/me').json()['data']
        self.assertEqual(profile['role'], 'mahasiswa')
        self.assertEqual(self.call('PUT', f'/classes/{self.other}/enrollment')['data']['status'], 'enrolled')
        self.assertEqual([c['id'] for c in self.call('GET', '/classes')['data']], [self.other])
        self.sign_in('admin')
        self.call('PUT', f'/quizzes/{other_quiz}/grades/2606887885', {'score': '45.5', 'expected_version': 0})
        self.call('PUT', f'/quizzes/{other_quiz}/publication', {'published': True, 'expected_version': 1})
        self.sign_in('staff.mhs')
        grades = self.call('GET', '/me/grades')['data']
        self.assertEqual(len(grades), 1)
        self.assertEqual(grades[0]['score'], '45.5')


if __name__ == '__main__':
    unittest.main()
