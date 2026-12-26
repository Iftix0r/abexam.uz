import html
import io
import json
import re
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Notification
from users.models import User
from .models import Exam, ExamAttempt, Question, Section, UserResult
from .passwords import exam_password, mark_exam_unlocked
from .views import _EXAM_PAID_TTL, _exam_paid_key, calc_writing_band, exam_is_paid, round_band


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class ManualWritingGradingTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user('student', password='pw')
        self.admin = User.objects.create_user('admin', password='pw', is_staff=True)
        self.exam = Exam.objects.create(title='Mock 1', price=0)
        reading = Section.objects.create(exam=self.exam, title='Reading', section_type='reading', order=1)
        self.q_read = Question.objects.create(
            section=reading, text='Capital of France?', question_type='gap_fill',
            correct_answer='SECRETANSWER', order=1,
        )
        writing = Section.objects.create(exam=self.exam, title='Writing', section_type='writing', order=2)
        self.w1 = Question.objects.create(section=writing, text='Task 1 prompt', question_type='writing_task', order=1)
        self.w2 = Question.objects.create(section=writing, text='Task 2 prompt', question_type='writing_task', order=2)

    def _submit(self, answers):
        self.client.force_login(self.student)
        resp = self.client.post(
            reverse('exams:submit_exam', args=[self.exam.pk]),
            data=json.dumps({'answers': answers}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        return resp.json()

    def test_writing_exam_is_held_pending_until_graded(self):
        data = self._submit({str(self.q_read.id): 'SECRETANSWER', str(self.w1.id): 'essay one', str(self.w2.id): 'essay two'})
        self.assertTrue(data['pending'])
        self.assertNotIn('score', data)
        result = UserResult.objects.get(pk=data['result_id'])
        self.assertTrue(result.is_pending)

        page = self.client.get(reverse('exams:result_detail', args=[result.pk]))
        self.assertContains(page, 'Natija hisoblanmoqda')
        self.assertNotContains(page, 'SECRETANSWER')
        self.assertNotContains(page, 'IELTS Band Score')

        self.client.force_login(self.admin)
        listing = self.client.get(reverse('panel:results') + '?status=pending')
        self.assertContains(listing, reverse('panel:result_grade', args=[result.pk]))
        form = self.client.get(reverse('panel:result_grade', args=[result.pk]))
        self.assertContains(form, 'essay two')
        self.assertContains(form, '1/1 to')  # reading correct-count shown to the grader
        # Band values must be posted in a parseable form regardless of the
        # site locale ('uz' renders floats as "6,0").
        self.assertContains(form, 'name="task1_band" id="task1_b11" value="6.0"')

        # Missing a task band → error, nothing released
        resp = self.client.post(reverse('panel:result_grade', args=[result.pk]), {'task1_band': '6.0'})
        self.assertEqual(resp.status_code, 200)
        result.refresh_from_db()
        self.assertTrue(result.is_pending)

        post = {
            'task1_band': '6.0', 'task1_feedback': 'feedback 1',
            'task2_band': '7.0', 'task2_lexical_resource': '7.5', 'task2_feedback': 'feedback 2',
            'speaking_band': '',
        }
        resp = self.client.post(reverse('panel:result_grade', args=[result.pk]), post)
        self.assertEqual(resp.status_code, 302)

        result.refresh_from_db()
        self.assertFalse(result.is_pending)
        self.assertEqual(result.writing_score, 6.5)  # (6 + 2*7) / 3 = 6.67 → 6.5
        self.assertEqual(result.graded_by, self.admin)
        self.assertTrue(Notification.objects.filter(user=self.student).exists())

        self.client.force_login(self.student)
        page = self.client.get(reverse('exams:result_detail', args=[result.pk]))
        self.assertContains(page, 'IELTS Band Score')
        self.assertContains(page, 'feedback 2')
        # Correct answers stay hidden from students even after grading
        self.assertNotContains(page, 'SECRETANSWER')

    def test_in_person_speaking_counts_toward_overall(self):
        data = self._submit({str(self.q_read.id): 'SECRETANSWER', str(self.w1.id): 'a', str(self.w2.id): 'b'})
        self.client.force_login(self.admin)
        url = reverse('panel:result_grade', args=[data['result_id']])
        self.client.post(url, {'task1_band': '6.0', 'task2_band': '6.0', 'speaking_band': '7.0',
                               'speaking_pronunciation': '7.0', 'speaking_feedback': 'good fluency'})
        result = UserResult.objects.get(pk=data['result_id'])
        self.assertEqual(result.speaking_score, 7.0)
        # reading 9.0 (1/1), writing 6.0, speaking 7.0 → 22/3 = 7.33 → 7.5
        self.assertEqual(result.score, 7.5)

        self.client.force_login(self.student)
        page = self.client.get(reverse('exams:result_detail', args=[result.pk]))
        self.assertContains(page, 'good fluency')

        # Clearing speaking later removes it from the overall band
        self.client.force_login(self.admin)
        self.client.post(url, {'task1_band': '6.0', 'task2_band': '6.0', 'speaking_band': ''})
        result.refresh_from_db()
        self.assertEqual(result.speaking_score, 0.0)
        self.assertEqual(result.score, 7.5)  # (9 + 6) / 2

    def test_exam_without_writing_is_graded_immediately(self):
        Question.objects.filter(question_type='writing_task').delete()
        Section.objects.filter(section_type='writing').delete()
        data = self._submit({str(self.q_read.id): 'SECRETANSWER'})
        self.assertNotIn('pending', data)
        self.assertGreater(data['score'], 0)
        page = self.client.get(reverse('exams:result_detail', args=[data['result_id']]))
        self.assertContains(page, '1/1 to')
        self.assertNotContains(page, 'SECRETANSWER')

    def test_answers_hidden_from_everyone(self):
        # Result pages never carry the answer key — not even for staff, and
        # no query param unlocks it.
        data = self._submit({str(self.q_read.id): 'wrong', str(self.w1.id): 'a', str(self.w2.id): 'b'})
        url = reverse('exams:result_detail', args=[data['result_id']])
        for user in (self.admin, self.student):
            self.client.force_login(user)
            self.assertNotContains(self.client.get(url), 'SECRETANSWER')
            self.assertNotContains(self.client.get(url + '?answers=1'), 'SECRETANSWER')

    def test_band_rounding(self):
        self.assertEqual(round_band(6.25), 6.5)
        self.assertEqual(round_band(6.75), 7.0)
        self.assertEqual(round_band(6.1), 6.0)
        self.assertEqual(calc_writing_band([6.0, 7.0]), 6.5)
        self.assertEqual(calc_writing_band([6.5]), 6.5)


class TestlarFilesTests(TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / '7').mkdir()
        (root / '7' / 'Listening 1.html').write_text('<html>L1</html>')
        (root / '7' / 'listening1.mp3').write_bytes(bytes(range(100)))
        (root / '7' / 'secret.pdf').write_bytes(b'pdf')
        (root / 'notes.html').write_text('top-level')
        self.override = override_settings(TESTLAR_DIR=root)
        self.override.enable()
        self.user = User.objects.create_user('admin1', password='pw', is_staff=True)

    def tearDown(self):
        self.override.disable()
        self.tmp.cleanup()

    def _url(self, name):
        return reverse('testlar_file', args=[7, name])

    def test_hidden_from_students(self):
        student = User.objects.create_user('student', password='pw')
        self.client.force_login(student)
        self.assertEqual(self.client.get(reverse('testlar')).status_code, 404)
        self.assertEqual(self.client.get(self._url('Listening 1.html')).status_code, 404)
        self.assertEqual(self.client.get(self._url('listening1.mp3')).status_code, 404)
        dashboard = self.client.get(reverse('dashboard'))
        self.assertNotContains(dashboard, reverse('testlar'))

    def test_staff_reach_it_from_the_panel_not_the_site_menu(self):
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse('dashboard')), reverse('testlar'))
        self.assertContains(self.client.get(reverse('panel:exam_passwords')), reverse('testlar'))
        self.assertEqual(self.client.get(reverse('testlar')).status_code, 200)

    def test_requires_login(self):
        self.assertEqual(self.client.get(reverse('testlar')).status_code, 302)
        self.assertEqual(self.client.get(self._url('Listening 1.html')).status_code, 302)

    @override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
    def test_list_shows_html_tests(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse('testlar'))
        self.assertContains(resp, 'Listening 1')
        self.assertNotContains(resp, 'secret')

    def test_serves_test_page(self):
        from django.core.cache import cache
        from .passwords import testlar_password
        cache.clear()
        self.client.force_login(self.user)
        url = self._url('Listening 1.html')
        # to'plam paroli kiritilmaguncha test o'rniga parol so'raladi
        resp = self.client.get(url)
        self.assertContains(resp, 'Test paroli kerak')
        self.assertNotContains(resp, 'L1</html>')
        wrong = '000000' if testlar_password(7) != '000000' else '111111'
        self.client.post(url, {'password': wrong})
        self.assertContains(self.client.get(url), 'Test paroli kerak')
        resp = self.client.post(url, {'password': testlar_password(7)})
        self.assertRedirects(resp, url, fetch_redirect_response=False)
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(b''.join(resp.streaming_content), b'<html>L1</html>')

    def test_panel_shows_set_password(self):
        from .passwords import testlar_password
        staff = User.objects.create_user('teacher', password='pw', is_staff=True)
        self.client.force_login(staff)
        resp = self.client.get(reverse('panel:exam_passwords'))
        self.assertContains(resp, "Test to'plami 7")
        self.assertContains(resp, testlar_password(7))
        # admindan ham so'raladi
        self.assertContains(self.client.get(self._url('Listening 1.html')), 'Test paroli kerak')

    def test_blocks_raw_files_and_traversal(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self._url('secret.pdf')).status_code, 404)
        self.assertEqual(self.client.get(self._url('..')).status_code, 404)
        self.assertEqual(self.client.get(self._url('missing.html')).status_code, 404)

    def test_audio_range_request(self):
        self.client.force_login(self.user)
        resp = self.client.get(self._url('listening1.mp3'), HTTP_RANGE='bytes=10-19')
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(resp['Content-Range'], 'bytes 10-19/100')
        self.assertEqual(b''.join(resp.streaming_content), bytes(range(10, 20)))
        resp = self.client.get(self._url('listening1.mp3'), HTTP_RANGE='bytes=200-')
        self.assertEqual(resp.status_code, 416)


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class SeedTestlar7Tests(TestCase):
    """TESTLAR/7 dan yasalgan Full Mock Test 6/7 seed fayllari to'g'ri yuklanishi."""

    def setUp(self):
        import tempfile
        self.media = tempfile.TemporaryDirectory()
        self.override = override_settings(MEDIA_ROOT=self.media.name)
        self.override.enable()

    def tearDown(self):
        self.override.disable()
        self.media.cleanup()

    def test_seed_and_open(self):
        from django.core.management import call_command
        for n in (6, 7):
            call_command('seed_cambridge', file=f'data/cambridge/ielts_full_mock_test_{n}.json', stdout=io.StringIO())
            exam = Exam.objects.get(title=f'IELTS Full Mock Test {n}')
            listening, reading, writing = exam.sections.order_by('order')
            self.assertEqual(listening.questions.count(), 40)
            self.assertEqual(reading.questions.count(), 40)
            self.assertEqual(writing.questions.count(), 2)
            self.assertTrue(listening.audio_file.name.startswith('exams/audio/listening'))
            self.assertTrue(writing.image)

        # qayta yuklash audio/rasmni ko'paytirmaydi
        call_command('seed_cambridge', file='data/cambridge/ielts_full_mock_test_7.json', stdout=io.StringIO())
        exam = Exam.objects.get(title='IELTS Full Mock Test 7')
        self.assertEqual(exam.sections.get(order=1).audio_file.name, 'exams/audio/listening2.mp3')

        user = User.objects.create_user('student', password='pw')
        self.client.force_login(user)
        mark_exam_unlocked(user.pk, exam.pk)
        resp = self.client.get(reverse('exams:take_exam', args=[exam.pk]))
        self.assertContains(resp, 'Rethinking the Past')
        # audio bor Listening'da transkript (javoblar) sahifaga chiqmaydi
        self.assertNotContains(resp, 'The idea is hugely popular with local chefs')

    def test_seed_testlar8(self):
        from django.core.management import call_command
        for n in (8, 9):
            call_command('seed_cambridge', file=f'data/cambridge/ielts_full_mock_test_{n}.json', stdout=io.StringIO())
            exam = Exam.objects.get(title=f'IELTS Full Mock Test {n}')
            listening, reading, writing = exam.sections.order_by('order')
            self.assertEqual(listening.questions.count(), 40)
            self.assertEqual(reading.questions.count(), 40)
            self.assertEqual(writing.questions.count(), 2)
            self.assertTrue(listening.audio_file)
            self.assertTrue(writing.image)
        exam = Exam.objects.get(title='IELTS Full Mock Test 8')
        self.assertIn('16', exam.sections.get(order=1).extra_data['question_images'])

    def test_seed_testlar9_notes_boxes(self):
        """Listening Part 1/4 notes render as one box with the gaps inside
        the text, not as ten separate questions."""
        from django.core.management import call_command
        for n in (10, 11):
            call_command('seed_cambridge', file=f'data/cambridge/ielts_full_mock_test_{n}.json', stdout=io.StringIO())
            exam = Exam.objects.get(title=f'IELTS Full Mock Test {n}')
            listening, reading, writing = exam.sections.order_by('order')
            self.assertEqual(listening.questions.count(), 40)
            self.assertEqual(reading.questions.count(), 40)
            self.assertEqual(writing.questions.count(), 2)
            self.assertEqual(set(listening.extra_data['notes']), {'1', '31'})

        exam = Exam.objects.get(title='IELTS Full Mock Test 11')
        user = User.objects.create_user('student9', password='pw')
        self.client.force_login(user)
        mark_exam_unlocked(user.pk, exam.pk)
        resp = self.client.get(reverse('exams:take_exam', args=[exam.pk]))
        html = resp.content.decode()
        self.assertContains(resp, '<div class="notes-box-title">Getting a job with an airline</div>', html=True)
        self.assertNotRegex(html, r'\[\[\d+\]\]')
        q1 = exam.sections.get(order=1).questions.get(order=1)
        self.assertIn(f'<span class="notes-gap" id="qitem-{q1.id}"><span class="question-num">1</span>', html)
        # the gap's own input is the one answers are saved from
        self.assertEqual(html.count(f'data-qid="{q1.id}"'), 1)

    def test_seed_testlar11_full_mocks(self):
        """TESTLAR/11 supplies two complete database-backed mock exams."""
        from django.core.management import call_command

        expected_audio = {14: 'listening14.mp3', 15: 'listening15.mp3'}
        for number in (14, 15):
            call_command(
                'seed_cambridge',
                file=f'data/cambridge/ielts_full_mock_test_{number}.json',
                stdout=io.StringIO(),
            )
            exam = Exam.objects.get(title=f'IELTS Full Mock Test {number}')
            listening, reading, writing = exam.sections.order_by('order')
            self.assertEqual(listening.questions.count(), 40)
            self.assertEqual(reading.questions.count(), 40)
            self.assertEqual(writing.questions.count(), 2)
            self.assertNotIn('<p></p>', reading.content)
            self.assertEqual(reading.content.count('<h2>'), 3)
            self.assertGreaterEqual(reading.content.count('<p>'), 15)
            first_notes_order = '7' if number == 14 else '8'
            self.assertIn(first_notes_order, reading.extra_data['notes'])
            first_notes = reading.extra_data['notes'][first_notes_order]
            expected_orders = range(7, 14) if number == 14 else range(8, 14)
            for order in expected_orders:
                self.assertIn(f'[[{order}]]', first_notes)
            if number == 15:
                film_notes = listening.extra_data['notes']['1']
                self.assertNotIn('<h5>Film Club</h5>', film_notes)
                self.assertIn('<li>free entry to club films</li>', film_notes)
                self.assertIn('<li>cartoon aimed at adults</li>', film_notes)
                for order in range(1, 11):
                    self.assertIn(f'[[{order}]]', film_notes)
                office_notes = listening.extra_data['notes']['31']
                self.assertNotIn('<h5>Office Design</h5>', office_notes)
                self.assertIn('<h5>1960s to present</h5>', office_notes)
                self.assertIn('<h5>Survey results</h5>', office_notes)
                self.assertIn('they improve teamwork and communication', office_notes)
                for order in range(31, 41):
                    self.assertIn(f'[[{order}]]', office_notes)
            self.assertEqual(
                list(writing.questions.order_by('order').values_list('question_type', 'word_limit')),
                [('writing_task', 150), ('writing_task', 250)],
            )
            self.assertTrue(listening.audio_file.name.endswith(expected_audio[number]))
            self.assertTrue(writing.image)

        listening14 = Exam.objects.get(title='IELTS Full Mock Test 14').sections.get(order=1)
        self.assertIn('16', listening14.extra_data['question_images'])
        self.assertEqual(set(listening14.extra_data['notes']), {'1', '31'})

        # Part 4 must be rendered as the single Crisis Communication Theory
        # notes table shown in the source test, with questions 31--40 inside
        # the text instead of ten repeated standalone question cards.
        user = User.objects.create_user('student14', password='pw')
        self.client.force_login(user)
        exam14 = listening14.exam
        mark_exam_unlocked(user.pk, exam14.pk)
        resp = self.client.get(reverse('exams:take_exam', args=[exam14.pk]))
        html = resp.content.decode()
        self.assertContains(resp, 'id="vsTheme"')
        self.assertContains(resp, "document.documentElement.dataset.examTheme = dark ? 'dark' : 'light'")
        self.assertContains(resp, '<div class="notes-box-title">Crisis Communication Theory</div>', html=True)
        self.assertContains(resp, 'Complete the notes. Write ONE WORD ONLY.')
        self.assertContains(resp, '<h5>Why do we need theory?</h5>', html=True)
        self.assertContains(resp, '<h5>Types of crisis</h5>', html=True)
        self.assertContains(resp, '<h5>Suggested response for all crises</h5>', html=True)
        self.assertContains(resp, '<h5>Strategies to influence people’s thinking</h5>', html=True)
        self.assertContains(resp, '<h5>Protecting the organisation’s reputation</h5>', html=True)
        # Test 14/15 Reading content uses three article-title H2 elements
        # instead of explicit "READING PASSAGE N" markers. The client-side
        # passage switcher must recognise that seeded format too.
        self.assertContains(resp, "if (type === 'reading' && headings.length < 2)")
        self.assertContains(resp, "if (titleHeadings.length >= 3) headings = titleHeadings.slice(0, 3)")
        for order in range(31, 41):
            question = listening14.questions.get(order=order)
            self.assertIn(
                f'<span class="notes-gap" id="qitem-{question.id}"><span class="question-num">{order}</span>',
                html,
            )
            self.assertEqual(html.count(f'data-qid="{question.id}"'), 1)

    def test_seed_testlar12_full_mock(self):
        """TESTLAR/12 supplies one complete database-backed mock exam."""
        from django.core.management import call_command

        call_command(
            'seed_cambridge',
            file='data/cambridge/ielts_full_mock_test_16.json',
            stdout=io.StringIO(),
        )
        exam = Exam.objects.get(title='IELTS Full Mock Test 16')
        listening, reading, writing = exam.sections.order_by('order')
        self.assertEqual(listening.questions.count(), 40)
        self.assertEqual(reading.questions.count(), 40)
        self.assertEqual(writing.questions.count(), 2)
        self.assertEqual(reading.content.count('<h2>'), 3)
        self.assertGreaterEqual(reading.content.count('<p>'), 20)
        self.assertEqual(reading.content.count('The problems of getting around the city of Dar es Salaam'), 1)
        self.assertIn('Dar es Salaam', reading.content)
        self.assertIn('Improving Patient Safety', reading.content)
        self.assertEqual(reading.questions.get(order=4).correct_answer, 'NOT GIVEN')
        self.assertTrue(listening.audio_file.name.endswith('listening16.mp3'))
        self.assertIn('15', listening.extra_data['question_images'])
        self.assertEqual(set(listening.extra_data['notes']), {'1', '31'})
        self.assertTrue(writing.image)
        self.assertEqual(
            list(writing.questions.order_by('order').values_list('question_type', 'word_limit')),
            [('writing_task', 150), ('writing_task', 250)],
        )

        # Re-importing an edited seed is the normal admin workflow. It must
        # update this exam in place without duplicating sections or questions.
        call_command(
            'seed_cambridge',
            file='data/cambridge/ielts_full_mock_test_16.json',
            stdout=io.StringIO(),
        )
        exam.refresh_from_db()
        self.assertEqual(exam.sections.count(), 3)
        self.assertEqual(
            list(exam.sections.order_by('order').values_list('questions__order', flat=True)).count(1),
            3,
        )
        self.assertEqual(sum(section.questions.count() for section in exam.sections.all()), 82)

    def test_seed_testlar13_full_mocks(self):
        """TESTLAR/13 supplies two complete database-backed mock exams."""
        from django.core.management import call_command

        expected = {
            17: {'audio': 'listening17.mp3', 'titles': ('Seaweed', 'Public Art Programs', 'The Long Road to Artificial Intelligence'),
                 'listening_notes': {'1', '6', '13', '31'}, 'reading_notes': {'6', '24', '31'}},
            18: {'audio': 'listening18.mp3', 'titles': ('The Importance of Business Cards', 'Nanotechnology', 'Slowness'),
                 'listening_notes': {'1', '31'}, 'reading_notes': {'6', '14', '32'}},
        }
        for number, spec in expected.items():
            call_command('seed_cambridge', file=f'data/cambridge/ielts_full_mock_test_{number}.json', stdout=io.StringIO())
            exam = Exam.objects.get(title=f'IELTS Full Mock Test {number}')
            listening, reading, writing = exam.sections.order_by('order')
            self.assertEqual(listening.questions.count(), 40)
            self.assertEqual(reading.questions.count(), 40)
            self.assertEqual(writing.questions.count(), 2)
            self.assertEqual(reading.content.count('<h2>'), 3)
            for title in spec['titles']:
                self.assertIn(title, reading.content)
            self.assertNotIn('<p></p>', reading.content)
            self.assertTrue(listening.audio_file.name.endswith(spec['audio']))
            self.assertEqual(set(listening.extra_data['notes']), spec['listening_notes'])
            self.assertEqual(set(reading.extra_data['notes']), spec['reading_notes'])
            # Every notes gap belongs to a question of the same section.
            for section in (listening, reading):
                orders = set(section.questions.values_list('order', flat=True))
                for first, template in section.extra_data['notes'].items():
                    for gap in re.findall(r'\[\[(\d+)\]\]', template):
                        self.assertIn(int(gap), orders)
                    # The box title comes from the first question's "[Title]";
                    # the notes must not repeat it as their own heading.
                    title = re.match(r'\[([^\]]+)\]', section.questions.get(order=int(first)).text)
                    if title:
                        self.assertNotIn(f'<h5>{title.group(1)}</h5>', template)
            self.assertTrue(writing.image)
            self.assertEqual(
                list(writing.questions.order_by('order').values_list('question_type', 'word_limit')),
                [('writing_task', 150), ('writing_task', 250)],
            )

        listening18 = Exam.objects.get(title='IELTS Full Mock Test 18').sections.get(order=1)
        self.assertIn('27', listening18.extra_data['question_images'])
        # "Choose TWO" pairs share one slash answer so either order scores.
        listening17 = Exam.objects.get(title='IELTS Full Mock Test 17').sections.get(order=1)
        self.assertEqual(
            list(listening17.questions.filter(order__in=(19, 20)).values_list('correct_answer', flat=True)),
            ['B/E', 'B/E'],
        )

        # Every [[n]] gap renders as an input inside its notes box.
        user = User.objects.create_user('student13', password='pw')
        self.client.force_login(user)
        for number in (17, 18):
            exam = Exam.objects.get(title=f'IELTS Full Mock Test {number}')
            mark_exam_unlocked(user.pk, exam.pk)
            resp = self.client.get(reverse('exams:take_exam', args=[exam.pk]))
            self.assertEqual(resp.status_code, 200)
            self.assertNotRegex(resp.content.decode(), r'\[\[\d+\]\]')
            if number == 17:
                # Listening Q1-5 is a table; it scrolls sideways on phones.
                self.assertContains(resp, '<div class="notes-table-wrap"><table class="notes-table">')
                self.assertContains(resp, '<div class="notes-box-title">Ohope Holiday Park: Accommodation</div>', html=True)

    def test_seed_testlar14_full_mocks(self):
        """TESTLAR/14 supplies Mock Tests 19 and 20."""
        from django.core.management import call_command

        expected = {
            19: {'audio': 'listening19.mp3', 'titles': ('Rubber', 'Decision Fatigue', 'The Pirahã people of Brazil'),
                 'listening_notes': {'1', '31'}, 'reading_notes': {'7', '20', '33'}},
            20: {'audio': 'listening20.mp3', 'titles': ('The English canal system', 'The Myth of the Eight-hour Sleep', 'Music soothes and awes'),
                 'listening_notes': {'1', '31'}, 'reading_notes': {'6', '24'}},
        }
        for number, spec in expected.items():
            call_command('seed_cambridge', file=f'data/cambridge/ielts_full_mock_test_{number}.json', stdout=io.StringIO())
            exam = Exam.objects.get(title=f'IELTS Full Mock Test {number}')
            listening, reading, writing = exam.sections.order_by('order')
            self.assertEqual(listening.questions.count(), 40)
            self.assertEqual(reading.questions.count(), 40)
            self.assertEqual(writing.questions.count(), 2)
            self.assertEqual(reading.content.count('<h2>'), 3)
            for title in spec['titles']:
                self.assertIn(title, reading.content)
            self.assertNotIn('<p></p>', reading.content)
            self.assertTrue(listening.audio_file.name.endswith(spec['audio']))
            self.assertEqual(set(listening.extra_data['notes']), spec['listening_notes'])
            self.assertEqual(set(reading.extra_data['notes']), spec['reading_notes'])
            for section in (listening, reading):
                orders = set(section.questions.values_list('order', flat=True))
                for template in section.extra_data['notes'].values():
                    for gap in re.findall(r'\[\[(\d+)\]\]', template):
                        self.assertIn(int(gap), orders)
                # Every question has a key.
                self.assertFalse(section.questions.filter(correct_answer='').exists())
            self.assertTrue(writing.image)

        listening19 = Exam.objects.get(title='IELTS Full Mock Test 19').sections.get(order=1)
        self.assertIn('11', listening19.extra_data['question_images'])

        user = User.objects.create_user('student14', password='pw')
        self.client.force_login(user)
        for number in (19, 20):
            exam = Exam.objects.get(title=f'IELTS Full Mock Test {number}')
            mark_exam_unlocked(user.pk, exam.pk)
            resp = self.client.get(reverse('exams:take_exam', args=[exam.pk]))
            self.assertEqual(resp.status_code, 200)
            self.assertNotRegex(resp.content.decode(), r'\[\[\d+\]\]')


    def test_seed_testlar15_full_mocks(self):
        """TESTLAR/15 supplies Mock 21 and 22 (Mock 19/20 come from TESTLAR/14)."""
        from django.core.management import call_command

        expected = {
            # Birdseye: 8 paragraphs; invasive species A-H; Asian space A-F.
            21: {'titles': ('Clarence Birdseye', 'The impact of invasive species', 'Asian space'),
                 'paragraphs': 8 + 8 + 6, 'listening_notes': {'1', '31'}, 'reading_notes': {'1', '24'},
                 'images': {'17'}, 'pairs': {20: 'D/E', 21: 'D/E', 22: 'B/D', 23: 'B/D'}},
            # Each passage has a subtitle; survivor 8, Ideal Homes A-K, Mind 7.
            22: {'titles': ("A survivor's story", 'Ideal Homes', 'Mapping the Mind'),
                 'paragraphs': 9 + 12 + 8, 'listening_notes': {'1', '31'}, 'reading_notes': {'8'},
                 'images': set(), 'pairs': {}},
        }
        user = User.objects.create_user('student15', password='pw')
        self.client.force_login(user)
        for number, spec in expected.items():
            call_command('seed_cambridge', file=f'data/cambridge/ielts_full_mock_test_{number}.json', stdout=io.StringIO())
            exam = Exam.objects.get(title=f'IELTS Full Mock Test {number}')
            listening, reading, writing = exam.sections.order_by('order')
            self.assertEqual(listening.questions.count(), 40)
            self.assertEqual(reading.questions.count(), 40)
            self.assertEqual(writing.questions.count(), 2)
            self.assertEqual(reading.content.count('<h2>'), 3)
            for title in spec['titles']:
                self.assertIn(html.escape(title), reading.content)
            self.assertEqual(reading.content.count('<p>'), spec['paragraphs'])
            self.assertNotIn('<p></p>', reading.content)
            self.assertTrue(listening.audio_file.name.endswith(f'listening{number}.mp3'))
            self.assertEqual(set(listening.extra_data['notes']), spec['listening_notes'])
            self.assertEqual(set(reading.extra_data['notes']), spec['reading_notes'])
            self.assertEqual(set(listening.extra_data.get('question_images') or {}), spec['images'])
            for section in (listening, reading):
                orders = set(section.questions.values_list('order', flat=True))
                for template in section.extra_data['notes'].values():
                    for gap in re.findall(r'\[\[(\d+)\]\]', template):
                        self.assertIn(int(gap), orders)
            for order, answer in spec['pairs'].items():
                self.assertEqual(reading.questions.get(order=order).correct_answer, answer)
            self.assertTrue(writing.image)

            mark_exam_unlocked(user.pk, exam.pk)
            resp = self.client.get(reverse('exams:take_exam', args=[exam.pk]))
            self.assertEqual(resp.status_code, 200)
            self.assertNotRegex(resp.content.decode(), r'\[\[\d+\]\]')

        # Listening "Choose TWO" pairs in Mock 22 share one slash answer.
        listening22 = Exam.objects.get(title='IELTS Full Mock Test 22').sections.get(order=1)
        self.assertEqual(
            list(listening22.questions.filter(order__in=(27, 28, 29, 30)).values_list('correct_answer', flat=True)),
            ['B/D', 'B/D', 'B/E', 'B/E'],
        )


class QuestionHeadingTests(TestCase):
    """Guruh nomi va ko'rsatmasi ("[Title] Instructions\\n…") 1-savol matniga
    qo'shilib ketmasdan, alohida sarlavha bo'lib chiqadi."""

    def test_split(self):
        from .views import _split_question_heading
        self.assertEqual(
            _split_question_heading('[The coconut palm] Complete the notes below.\nCoconuts grow on ___'),
            ('The coconut palm', 'Complete the notes below.', 'Coconuts grow on ___'))
        self.assertEqual(
            _split_question_heading('Choose the correct letter, A, B or C.\nWhy?'),
            ('', 'Choose the correct letter, A, B or C.', 'Why?'))
        self.assertEqual(_split_question_heading('Plain question'), ('', '', 'Plain question'))

    def test_take_exam_renders_heading_separately(self):
        exam = Exam.objects.create(title='Heading test', duration_minutes=60)
        section = Section.objects.create(exam=exam, title='Reading', section_type='reading', order=1)
        Question.objects.create(section=section, order=1, question_type='gap_fill', correct_answer='x',
                                text='[Customer Satisfaction Survey] Complete the form below.\nName: ___')
        Question.objects.create(section=section, order=2, question_type='gap_fill', correct_answer='y',
                                text='Occupation: ___')
        user = User.objects.create_user('reader', password='pw')
        self.client.force_login(user)
        mark_exam_unlocked(user.pk, exam.pk)
        resp = self.client.get(reverse('exams:take_exam', args=[exam.pk]))
        self.assertContains(resp, '<div class="q-heading-title">Customer Satisfaction Survey</div>', html=True)
        self.assertContains(resp, '<div class="q-heading-instr">Complete the form below.</div>', html=True)
        self.assertNotContains(resp, '[Customer Satisfaction Survey]')


class ExamPasswordTests(TestCase):
    """Imtihonni boshlash uchun har soatda o'zgaradigan test paroli."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = User.objects.create_user('student', password='pw')
        self.exam = Exam.objects.create(title='Password test', price=0)
        section = Section.objects.create(exam=self.exam, title='Reading', section_type='reading', order=1)
        Question.objects.create(section=section, text='q', question_type='gap_fill', correct_answer='a', order=1)
        self.client.force_login(self.user)
        self.take = reverse('exams:take_exam', args=[self.exam.pk])
        self.unlock = reverse('exams:unlock_exam', args=[self.exam.pk])
        self.detail = reverse('exams:exam_detail', args=[self.exam.pk])

    def test_password_changes_hourly_and_per_exam(self):
        from .passwords import check_exam_password
        t = 1_800_000_000 - 1_800_000_000 % 3600  # on the hour
        self.assertRegex(exam_password(self.exam.pk, now=t), r'^\d{6}$')
        self.assertEqual(exam_password(self.exam.pk, now=t), exam_password(self.exam.pk, now=t + 3599))
        self.assertNotEqual(exam_password(self.exam.pk, now=t), exam_password(self.exam.pk, now=t + 3600))
        self.assertNotEqual(exam_password(self.exam.pk, now=t), exam_password(self.exam.pk + 1, now=t))
        old = exam_password(self.exam.pk, now=t - 1)
        self.assertTrue(check_exam_password(self.exam.pk, old, now=t + 5 * 60))   # grace
        self.assertFalse(check_exam_password(self.exam.pk, old, now=t + 15 * 60))
        self.assertFalse(check_exam_password(self.exam.pk + 1, exam_password(self.exam.pk, now=t), now=t))

    def test_take_requires_password(self):
        resp = self.client.get(self.take)
        self.assertRedirects(resp, self.detail, fetch_redirect_response=False)
        self.assertContains(self.client.get(self.detail), self.unlock)

    def test_wrong_password_rejected(self):
        resp = self.client.post(self.unlock, {'password': '000000' if exam_password(self.exam.pk) != '000000' else '111111'})
        self.assertRedirects(resp, self.detail, fetch_redirect_response=False)
        self.assertEqual(self.client.get(self.take).status_code, 302)

    def test_correct_password_unlocks_until_submit(self):
        resp = self.client.post(self.unlock, {'password': exam_password(self.exam.pk)})
        self.assertRedirects(resp, self.take, fetch_redirect_response=False)
        self.assertEqual(self.client.get(self.take).status_code, 200)
        self.client.post(reverse('exams:submit_exam', args=[self.exam.pk]),
                         data=json.dumps({'answers': {}}), content_type='application/json')
        self.assertEqual(self.client.get(self.take).status_code, 302)

    def test_lockout_after_many_failures(self):
        wrong = '000000' if exam_password(self.exam.pk) != '000000' else '111111'
        for _ in range(5):
            self.client.post(self.unlock, {'password': wrong})
        self.client.post(self.unlock, {'password': exam_password(self.exam.pk)})
        self.assertEqual(self.client.get(self.take).status_code, 302)

    def test_admins_asked_too_unless_setting_off(self):
        from core.models import SiteSettings
        for name, flags in (('teacher', {'is_staff': True}), ('boss', {'is_staff': True, 'is_superuser': True})):
            self.client.force_login(User.objects.create_user(name, password='pw', **flags))
            self.assertEqual(self.client.get(self.take).status_code, 302)
            # panelning "Talaba sifatida ko'rish" havolasi parolsiz ochadi
            self.assertEqual(self.client.get(self.take + '?preview=1').status_code, 200)
        site = SiteSettings.get()
        site.exam_password_required = False
        site.save()
        self.assertEqual(self.client.get(self.take).status_code, 200)

    def test_panel_lists_current_password(self):
        staff = User.objects.create_user('teacher', password='pw', is_staff=True)
        self.client.force_login(staff)
        resp = self.client.get(reverse('panel:exam_passwords'))
        self.assertContains(resp, exam_password(self.exam.pk))

    def test_panel_toggle_turns_password_off_and_on(self):
        toggle = reverse('panel:exam_password_toggle')
        self.assertEqual(self.client.post(toggle, {'enabled': '0'}).status_code, 302)  # o'quvchi — panelga kira olmaydi
        self.assertEqual(self.client.get(self.take).status_code, 302)
        student = self.client.session.get('_auth_user_id')
        self.client.force_login(User.objects.create_user('teacher', password='pw', is_staff=True))
        self.assertRedirects(self.client.post(toggle, {'enabled': '0'}), reverse('panel:exam_passwords'),
                             fetch_redirect_response=False)
        self.client.force_login(User.objects.get(pk=student))
        self.assertEqual(self.client.get(self.take).status_code, 200)
        self.client.force_login(User.objects.get(username='teacher'))
        self.client.post(toggle, {'enabled': '1'})
        self.client.force_login(User.objects.get(pk=student))
        self.assertEqual(self.client.get(self.take).status_code, 302)


class CameraProctoringTests(TestCase):
    """Imtihon paytida kameradan kadrlar va «Jonli imtihon»da kuzatish."""
    JPEG = b'\xff\xd8\xff\xe0' + b'0' * 500

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = User.objects.create_user('student', password='pw')
        self.exam = Exam.objects.create(title='Camera test', price=0)
        self.attempt = ExamAttempt.objects.create(user=self.user, exam=self.exam, client_id='abc-123')
        self.frame_url = reverse('exams:camera_frame', args=[self.exam.pk])
        self.panel_url = reverse('panel:attempt_camera', args=[self.attempt.pk])
        self.staff = User.objects.create_user('teacher', password='pw', is_staff=True)

    def _send(self, body=None):
        self.client.force_login(self.user)
        return self.client.post(self.frame_url, data=body or self.JPEG, content_type='image/jpeg',
                                HTTP_X_ATTEMPT_ID='abc-123')

    def test_rejects_non_jpeg(self):
        self.assertEqual(self._send(b'not an image').status_code, 400)

    def test_staff_sees_latest_frame_and_watching_speeds_it_up(self):
        self.assertEqual(self._send().json()['interval'], 3000)
        self.client.force_login(self.staff)
        resp = self.client.get(self.panel_url + '?watch=1')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'image/jpeg')
        self.assertEqual(resp.content, self.JPEG)
        self.assertEqual(self._send().json()['interval'], 1000)

    def test_no_frame_is_404_and_students_cannot_watch(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.panel_url).status_code, 404)
        self._send()
        self.assertEqual(self.client.get(self.panel_url).status_code, 302)  # student → login

    def test_live_video_signalling(self):
        live_staff = reverse('panel:attempt_camera_live', args=[self.attempt.pk])
        live_student = reverse('exams:camera_live', args=[self.exam.pk])
        self.assertEqual(self._send().json()['live'], [])
        self.client.force_login(self.staff)
        session = self.client.post(live_staff, data=json.dumps({'action': 'start'}),
                                   content_type='application/json').json()['session']
        # o'quvchi sahifasi keyingi kadr javobida chaqiruvni oladi
        self.assertEqual(self._send().json()['live'], [{'session': session, 'quality': 'high'}])
        self.assertEqual(self.client.post(live_student, data=json.dumps(
            {'attempt_id': 'abc-123', 'session': 'other', 'sdp': 'v=0'}), content_type='application/json').status_code, 400)
        self.client.post(live_student, data=json.dumps({'attempt_id': 'abc-123', 'session': session, 'sdp': 'OFFER'}),
                         content_type='application/json')
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(live_staff, {'session': session}).json()['offer'], 'OFFER')
        self.client.post(live_staff, data=json.dumps({'action': 'answer', 'session': session, 'sdp': 'ANSWER'}),
                         content_type='application/json')
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(live_student, {'attempt_id': 'abc-123', 'session': session}).json()['answer'], 'ANSWER')

    def test_relayed_clips(self):
        clip_staff = reverse('panel:attempt_camera_clip', args=[self.attempt.pk])
        clip_student = reverse('exams:camera_clip', args=[self.exam.pk])
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(clip_staff).status_code, 204)  # ko'rish so'rovi yuborildi
        self.assertTrue(self._send().json()['relay'])
        for seq in (100, 200):
            self.client.post(clip_student, data=b'WEBM%d' % seq, content_type='video/webm;codecs=vp8',
                             HTTP_X_ATTEMPT_ID='abc-123', HTTP_X_CLIP_SEQ=str(seq))
        self.client.force_login(self.staff)
        first = self.client.get(clip_staff, {'after': 0})  # eng yangisidan boshlaydi
        self.assertEqual((first['X-Clip-Seq'], first.content), ('200', b'WEBM200'))
        self.assertEqual(self.client.get(clip_staff, {'after': 100}).content, b'WEBM200')
        self.assertEqual(self.client.get(clip_staff, {'after': 200}).status_code, 204)

    def test_exam_page_uses_camera_when_enabled(self):
        from core.models import SiteSettings
        self.client.force_login(self.user)
        mark_exam_unlocked(self.user.pk, self.exam.pk)
        take = reverse('exams:take_exam', args=[self.exam.pk])
        self.assertContains(self.client.get(take), 'const CAMERA_ENABLED = true;')
        site = SiteSettings.get()
        site.camera_proctoring = False
        site.save()
        self.assertContains(self.client.get(take), 'const CAMERA_ENABLED = false;')


class ChooseTwoGradingTests(TestCase):
    """"Choose TWO letters" juftligida bir xil to'g'ri harf ikki marta ball bermaydi."""

    def setUp(self):
        self.user = User.objects.create_user('student', password='pw')
        self.exam = Exam.objects.create(title='Pair test', price=0)
        section = Section.objects.create(exam=self.exam, title='Reading', section_type='reading', order=1)
        options = [{'key': k, 'text': k} for k in 'ABCDE']
        self.q1 = Question.objects.create(section=section, text='first answer', question_type='mcq',
                                          options=options, correct_answer='C/E', order=1)
        self.q2 = Question.objects.create(section=section, text='second answer', question_type='mcq',
                                          options=options, correct_answer='C/E', order=2)

    def _correct_count(self, a1, a2):
        self.client.force_login(self.user)
        resp = self.client.post(
            reverse('exams:submit_exam', args=[self.exam.pk]),
            data=json.dumps({'answers': {str(self.q1.id): a1, str(self.q2.id): a2}}),
            content_type='application/json',
        )
        result = UserResult.objects.get(pk=resp.json()['result_id'])
        return result.answers.filter(is_correct=True).count()

    def test_both_letters_score_two(self):
        self.assertEqual(self._correct_count('E', 'C'), 2)

    def test_same_letter_twice_scores_once(self):
        self.assertEqual(self._correct_count('C', 'C'), 1)

    def test_one_wrong_letter(self):
        self.assertEqual(self._correct_count('A', 'e'), 1)

    def test_pair_renders_as_one_two_tick_block(self):
        self.client.force_login(self.user)
        mark_exam_unlocked(self.user.pk, self.exam.pk)
        page = self.client.get(reverse('exams:take_exam', args=[self.exam.pk])).content.decode()
        self.assertIn(f'data-qids="{self.q1.id} {self.q2.id}"', page)
        self.assertEqual(page.count('class="mcq-option choose-option"'), 5)
        self.assertNotIn('second answer', page)


class ExamAttemptTests(TestCase):
    """Javoblar serverga autosave qilinadi, retry ikkinchi natija yaratmaydi,
    yuborilmagan urinishdan admin natija yarata oladi."""

    def setUp(self):
        self.user = User.objects.create_user('student', password='pw')
        self.admin = User.objects.create_user('admin', password='pw', is_staff=True)
        self.exam = Exam.objects.create(title='Attempt test', price=0)
        section = Section.objects.create(exam=self.exam, title='Reading', section_type='reading', order=1)
        self.q = Question.objects.create(section=section, text='q', question_type='gap_fill',
                                         correct_answer='paris', order=1)
        self.answers = {str(self.q.id): 'paris'}
        self.client.force_login(self.user)

    def _post(self, name, **payload):
        return self.client.post(reverse(f'exams:{name}', args=[self.exam.pk]),
                                data=json.dumps(payload), content_type='application/json')

    def test_autosave_keeps_latest_answers(self):
        self._post('autosave', attempt_id='a1', answers={str(self.q.id): 'lon'}, section='reading')
        self._post('autosave', attempt_id='a1', answers=self.answers, section='reading')
        attempt = ExamAttempt.objects.get()
        self.assertEqual(attempt.answers, self.answers)
        self.assertEqual(attempt.answered_count, 1)
        self.assertFalse(attempt.is_submitted)

    def test_retry_with_same_attempt_replays_first_result(self):
        first = self._post('submit_exam', attempt_id='a1', answers=self.answers).json()
        again = self._post('submit_exam', attempt_id='a1', answers=self.answers).json()
        self.assertEqual(first, again)
        self.assertEqual(UserResult.objects.filter(user=self.user).count(), 1)
        attempt = ExamAttempt.objects.get()
        self.assertEqual(attempt.result_id, first['result_id'])
        # a late autosave doesn't overwrite what was graded
        self._post('autosave', attempt_id='a1', answers={str(self.q.id): 'x'})
        attempt.refresh_from_db()
        self.assertEqual(attempt.answers, self.answers)

    def test_new_attempt_gets_new_result(self):
        self._post('submit_exam', attempt_id='a1', answers=self.answers)
        self._post('submit_exam', attempt_id='a2', answers=self.answers)
        self.assertEqual(UserResult.objects.filter(user=self.user).count(), 2)

    def test_failed_submit_keeps_answers_on_server(self):
        from unittest import mock
        with mock.patch('exams.views.create_result', side_effect=RuntimeError('boom')), \
                self.assertLogs('exams.submit', level='ERROR'):
            resp = self._post('submit_exam', attempt_id='a1', answers=self.answers)
        self.assertEqual(resp.status_code, 500)
        attempt = ExamAttempt.objects.get()
        self.assertEqual(attempt.answers, self.answers)
        self.assertFalse(attempt.is_submitted)
        self.assertIn('boom', attempt.last_error)
        self.assertFalse(UserResult.objects.exists())

    def test_submit_still_grades_when_attempt_storage_fails(self):
        from unittest import mock
        with mock.patch('exams.views.save_attempt', side_effect=RuntimeError('no such column')), \
                self.assertLogs('exams.submit', level='ERROR'):
            resp = self._post('submit_exam', attempt_id='a1', answers=self.answers)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(UserResult.objects.get().reading_score, 9.0)

    def test_admin_finalizes_unsent_attempt(self):
        self._post('autosave', attempt_id='a1', answers=self.answers, section='reading')
        attempt = ExamAttempt.objects.get()
        ExamAttempt.objects.filter(pk=attempt.pk).update(last_seen_at=attempt.last_seen_at - timedelta(minutes=10))

        self.client.force_login(self.admin)
        page = self.client.get(reverse('panel:attempts_live') + '?tab=unsent')
        self.assertContains(page, 'Natija yaratish')
        resp = self.client.post(reverse('panel:attempt_finalize', args=[attempt.pk])).json()
        self.assertTrue(resp['ok'])
        result = UserResult.objects.get(pk=resp['result_id'])
        self.assertEqual(result.user, self.user)
        self.assertEqual(result.reading_score, 9.0)
        self.assertTrue(Notification.objects.filter(user=self.user, title='Javoblaringiz qabul qilindi').exists())
        # finalizing twice is refused
        self.assertFalse(self.client.post(reverse('panel:attempt_finalize', args=[attempt.pk])).json()['ok'])

        # the student's own later resubmit gets that same result back
        self.client.force_login(self.user)
        data = self._post('submit_exam', attempt_id='a1', answers=self.answers).json()
        self.assertEqual(data['result_id'], result.pk)
        self.assertEqual(UserResult.objects.count(), 1)


class ResumeAttemptTests(TestCase):
    """Brauzer tozalansa ham o'quvchi serverdagi nusxadan to'xtagan joyidan davom etadi."""

    def setUp(self):
        self.user = User.objects.create_user('student', password='pw')
        self.exam = Exam.objects.create(title='Resume test', price=0)
        section = Section.objects.create(exam=self.exam, title='Reading', section_type='reading', order=1)
        self.q = Question.objects.create(section=section, text='q', question_type='gap_fill',
                                         correct_answer='paris', order=1)
        self.answers = {str(self.q.id): 'paris'}
        mark_exam_unlocked(self.user.pk, self.exam.pk)
        self.client.force_login(self.user)

    def _post(self, name, **payload):
        return self.client.post(reverse(f'exams:{name}', args=[self.exam.pk]),
                                data=json.dumps(payload), content_type='application/json')

    def _autosave(self, attempt_id='a1', minutes_ago=10, **meta):
        self._post('autosave', attempt_id=attempt_id, answers=self.answers, section='reading',
                   meta={'time_left': 1500, **meta})
        attempt = ExamAttempt.objects.get(client_id=attempt_id)
        ExamAttempt.objects.filter(pk=attempt.pk).update(
            last_seen_at=timezone.now() - timedelta(minutes=minutes_ago))
        return attempt

    def _resume(self, query=''):
        return self.client.get(reverse('exams:take_exam', args=[self.exam.pk]) + query).context['resume']

    def test_page_gets_the_saved_attempt(self):
        attempt = self._autosave(leave_count=2, away_seconds=30, pasted_chars=5)
        attempt.refresh_from_db()
        attempt.add_command(type='extra_time', seconds=300)
        attempt.save(update_fields=['commands'])

        resume = self._resume()
        self.assertEqual(resume['attempt_id'], 'a1')
        self.assertEqual(resume['answers'], self.answers)
        self.assertEqual(resume['section'], 'reading')
        self.assertEqual(resume['time_left'], 1500)
        self.assertEqual(resume['proctor'], {'leave_count': 2, 'away_seconds': 30, 'pasted_chars': 5})
        self.assertEqual(resume['last_command'], 1)
        self.assertFalse(resume['online'])
        self.assertGreaterEqual(resume['offline_seconds'], 600)

    def test_resumed_attempt_stays_one_row_and_one_result(self):
        self._autosave()
        resume = self._resume()
        self._post('autosave', attempt_id=resume['attempt_id'], answers=self.answers, section='reading')
        data = self._post('submit_exam', attempt_id=resume['attempt_id'], answers=self.answers).json()
        self.assertEqual(ExamAttempt.objects.count(), 1)
        self.assertEqual(ExamAttempt.objects.get().result_id, data['result_id'])
        self.assertEqual(UserResult.objects.count(), 1)

    def test_attempt_still_reporting_is_marked_online(self):
        self._autosave(minutes_ago=0)
        self.assertTrue(self._resume()['online'])

    def test_nothing_to_resume(self):
        self.assertIsNone(self._resume())
        # no answers yet
        self._post('autosave', attempt_id='empty', answers={}, section='reading')
        self.assertIsNone(self._resume())
        # too long ago
        self._autosave(minutes_ago=7 * 60)
        self.assertIsNone(self._resume())

    def test_empty_newer_attempt_does_not_hide_the_one_with_answers(self):
        self._autosave('a1')
        self._post('autosave', attempt_id='empty', answers={}, section='reading')
        self.assertEqual(self._resume()['attempt_id'], 'a1')

    def test_submit_closes_the_attempt(self):
        self._autosave()
        self._post('submit_exam', attempt_id='a1', answers=self.answers)
        mark_exam_unlocked(self.user.pk, self.exam.pk)  # submit relocks the exam
        self.assertIsNone(self._resume())

    def test_later_submit_closes_older_abandoned_attempt(self):
        self._autosave('old', minutes_ago=60)
        self._post('submit_exam', attempt_id='new', answers=self.answers)
        mark_exam_unlocked(self.user.pk, self.exam.pk)  # submit relocks the exam
        self.assertIsNone(self._resume())

    def test_deleted_attempt_cannot_be_resumed(self):
        self._autosave().delete()
        self.assertIsNone(self._resume())

    def test_other_students_attempt_is_not_offered(self):
        self._autosave()
        other = User.objects.create_user('other', password='pw')
        mark_exam_unlocked(other.pk, self.exam.pk)
        self.client.force_login(other)
        self.assertIsNone(self._resume())

    def test_staff_preview_never_resumes(self):
        self.user.is_staff = True
        self.user.save(update_fields=['is_staff'])
        self._autosave()
        self.assertIsNone(self._resume('?preview=1'))

    def test_answer_text_cannot_break_out_of_the_page_data(self):
        self.answers = {str(self.q.id): '</script><script>alert(1)</script>'}
        self._autosave()
        page = self.client.get(reverse('exams:take_exam', args=[self.exam.pk]))
        self.assertNotContains(page, '<script>alert(1)')

    def test_exam_page_says_continue(self):
        url = reverse('exams:exam_detail', args=[self.exam.pk])
        self.assertContains(self.client.get(url), 'Testni boshlash')
        self._autosave()
        page = self.client.get(url)
        self.assertContains(page, 'Testni davom ettirish')
        self.assertNotContains(page, 'Testni boshlash')

    def _make_paid(self):
        Exam.objects.filter(pk=self.exam.pk).update(price=1000)
        key = _exam_paid_key(self.user.pk, self.exam.pk)
        cache.delete(key)
        self.addCleanup(cache.delete, key)
        return key

    def test_paid_attempt_resumes_without_a_second_charge(self):
        key = self._make_paid()
        User.objects.filter(pk=self.user.pk).update(balance=1000)
        url = reverse('exams:take_exam', args=[self.exam.pk])
        self.client.get(url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.balance, 0)

        # each autosave restarts the paid flag's clock
        with mock.patch('exams.views.cache.touch', wraps=cache.touch) as touch:
            self._autosave()
        touch.assert_called_with(key, _EXAM_PAID_TTL)

        page = self.client.get(url)
        self.assertEqual(page.context['resume']['attempt_id'], 'a1')
        self.user.refresh_from_db()
        self.assertEqual(self.user.balance, 0)
        # the spent balance doesn't lock them out on the exam page either
        self.assertContains(self.client.get(reverse('exams:exam_detail', args=[self.exam.pk])),
                            'Testni davom ettirish')

    def test_autosave_alone_never_makes_an_exam_paid(self):
        self._make_paid()
        self._autosave()
        self.assertFalse(exam_is_paid(self.user.pk, self.exam.pk))


class LiveMonitoringTests(TestCase):
    """Jonli imtihon: nazorat ma'lumotlari, admin xabari/qo'shimcha vaqti, hammasini yakunlash."""

    def setUp(self):
        self.student = User.objects.create_user('student', password='pw')
        self.admin = User.objects.create_user('admin', password='pw', is_staff=True)
        self.exam = Exam.objects.create(title='Live test', price=0)
        section = Section.objects.create(exam=self.exam, title='Writing', section_type='writing', order=1)
        self.w = Question.objects.create(section=section, text='Task 1', question_type='writing_task', order=1)

    def _autosave(self, **payload):
        self.client.force_login(self.student)
        return self.client.post(reverse('exams:autosave', args=[self.exam.pk]),
                                data=json.dumps({'attempt_id': 'a1', **payload}),
                                content_type='application/json').json()

    def test_meta_counters_only_grow_and_heartbeat_keeps_answers(self):
        self._autosave(answers={str(self.w.id): 'one two three'}, meta={'leave_count': 4, 'pasted_chars': 300, 'time_left': 600})
        self._autosave(meta={'leave_count': 1, 'time_left': 580})  # reloaded page, heartbeat without answers
        attempt = ExamAttempt.objects.get()
        self.assertEqual(attempt.leave_count, 4)
        self.assertEqual(attempt.pasted_chars, 300)
        self.assertEqual(attempt.time_left, 580)
        self.assertEqual(attempt.answers, {str(self.w.id): 'one two three'})

        self.client.force_login(self.admin)
        page = self.client.get(reverse('panel:attempts_live'))
        self.assertContains(page, 'T1: 3 so')
        self.assertContains(page, '4 marta')
        detail = self.client.get(reverse('panel:attempt_detail', args=[attempt.pk]))
        self.assertContains(detail, 'one two three')

    def test_staff_commands_reach_the_page(self):
        self._autosave(answers={})
        self.client.force_login(self.admin)
        url = reverse('panel:attempts_command')
        self.client.post(url, data=json.dumps({'all_active': True, 'type': 'message', 'text': '10 daqiqa qoldi'}),
                         content_type='application/json')
        self.client.post(url, data=json.dumps({'all_active': True, 'type': 'extra_time', 'minutes': 5}),
                         content_type='application/json')
        commands = self._autosave()['commands']
        self.assertEqual([c['type'] for c in commands], ['message', 'extra_time'])
        self.assertEqual(commands[0]['text'], '10 daqiqa qoldi')
        self.assertEqual(commands[1]['seconds'], 300)
        self.assertLess(commands[0]['id'], commands[1]['id'])

    def test_staff_pause_state_reaches_every_autosave(self):
        self._autosave(answers={})
        self.client.force_login(self.admin)
        url = reverse('panel:attempts_command')
        self.client.post(url, data=json.dumps({'all_active': True, 'type': 'pause'}),
                         content_type='application/json')
        paused = self._autosave()
        self.assertTrue(paused['paused'])
        self.assertEqual(paused['commands'][-1]['type'], 'pause')

        self.client.force_login(self.admin)
        self.client.post(url, data=json.dumps({'all_active': True, 'type': 'resume'}),
                         content_type='application/json')
        self.assertFalse(self._autosave()['paused'])

    def test_finish_all_stops_open_pages(self):
        self._autosave(answers={str(self.w.id): 'essay'})
        self.client.force_login(self.admin)
        resp = self.client.post(reverse('panel:attempts_finish_all'), data=json.dumps({'exam': self.exam.pk}),
                                content_type='application/json').json()
        self.assertEqual(resp['done'], 1)
        reply = self._autosave(answers={str(self.w.id): 'essay plus more'})
        self.assertTrue(reply['submitted'])
        self.assertEqual(UserResult.objects.get().pk, reply['result_id'])
        self.assertEqual(ExamAttempt.objects.get().answers, {str(self.w.id): 'essay'})

    def test_two_devices_flagged(self):
        self._autosave(answers={})
        self.client.post(reverse('exams:autosave', args=[self.exam.pk]),
                         data=json.dumps({'attempt_id': 'other-pc', 'answers': {}}), content_type='application/json')
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('panel:attempts_live')), '2 qurilma', count=2)


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class ProctorAlarmSettingTests(TestCase):
    def test_alarm_follows_site_setting(self):
        from core.models import SiteSettings
        from django.core.cache import cache
        cache.clear()
        user = User.objects.create_user('student', password='pw')
        exam = Exam.objects.create(title='Alarm test', price=0)
        section = Section.objects.create(exam=exam, title='Reading', section_type='reading', order=1)
        Question.objects.create(section=section, text='q', question_type='gap_fill', correct_answer='a', order=1)
        self.client.force_login(user)
        mark_exam_unlocked(user.pk, exam.pk)
        url = reverse('exams:take_exam', args=[exam.pk])
        self.assertContains(self.client.get(url), 'const PROCTOR_ALARM = true;')
        site = SiteSettings.get()
        site.proctor_alarm = False
        site.save()
        self.assertContains(self.client.get(url), 'const PROCTOR_ALARM = false;')


class ExamLogoTests(TestCase):
    def test_logo_text_is_type_and_number(self):
        self.assertEqual(Exam(title='IELTS Full Mock Test 12').initials, 'M12')
        self.assertEqual(Exam(title='Reading Practice 5', exam_type='reading').initials, 'R5')
        self.assertEqual(Exam(title='Cambridge IELTS 17 — Test 1').initials, 'M1')

    def test_title_without_number_uses_initials(self):
        self.assertEqual(Exam(title='Academic writing').initials, 'AW')
        self.assertEqual(Exam(title='').initials, '?')


class TestFileLogoTests(TestCase):
    def test_logo_comes_from_kind_and_number(self):
        from .testlar import _file_info
        info = _file_info('3', 'Listening (4).html')
        self.assertEqual(info['initials'], 'L4')
        self.assertEqual(info['avatar_color'], _file_info('3', 'Listening (4).html')['avatar_color'])


class RatingTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.mock = Exam.objects.create(title='Mock 1', exam_type='mock')
        self.practice = Exam.objects.create(title='Reading 1', exam_type='reading')
        self.ali = User.objects.create_user('ali', password='pw', first_name='Ali', last_name='Valiyev')
        self.vali = User.objects.create_user('vali', password='pw', first_name='Vali')

    def _result(self, user, score, exam=None, **kwargs):
        return UserResult.objects.create(user=user, exam=exam or self.mock, score=score, **kwargs)

    def test_ranks_by_best_band_then_average(self):
        from .rating import exam_rating
        self._result(self.ali, 7)
        self._result(self.ali, 5)
        self._result(self.vali, 7)
        board = exam_rating(self.vali)
        self.assertEqual([r['name'] for r in board['rows']], ['Vali', 'Ali Valiyev'])
        self.assertEqual(board['me']['rank'], 1)
        self.assertTrue(board['rows'][0]['me'])

    def test_only_graded_results_of_students_count(self):
        from .rating import exam_rating
        boss = User.objects.create_user('boss', password='pw', is_staff=True)
        self._result(boss, 9)
        self._result(self.vali, 8, status=UserResult.STATUS_PENDING)
        self.assertEqual(exam_rating(self.ali)['total'], 0)
        self._result(self.ali, 0, exam=self.practice)
        self.assertEqual(exam_rating(self.ali)['total'], 1)

    def test_month_view_drops_old_results(self):
        from .rating import ALL_TIME, MONTH, exam_rating
        old = self._result(self.ali, 8)
        UserResult.objects.filter(pk=old.pk).update(completed_at=timezone.now() - timedelta(days=70))
        self.assertEqual(exam_rating(self.ali, MONTH)['total'], 0)
        self.assertEqual(exam_rating(self.ali, ALL_TIME)['total'], 1)

    def test_my_place_is_known_outside_the_shown_rows(self):
        from .rating import exam_rating
        self._result(self.ali, 8)
        self._result(self.vali, 6)
        board = exam_rating(self.vali, limit=1)
        self.assertEqual(len(board['rows']), 1)
        self.assertEqual(board['me']['rank'], 2)
        self.assertEqual(board['me']['gap'], 2)
        self.assertIsNone(exam_rating(self.ali)['me']['gap'])
        self.assertEqual(board['top_band'], 8)
        self.assertEqual(board['average'], 7)

    def test_phone_number_never_shows(self):
        phone_user = User.objects.create_user('998901234567', password='pw', phone_number='+998901234567')
        self._result(phone_user, 8)
        self.client.force_login(self.ali)
        page = self.client.get(reverse('rating'), {'period': 'all'})
        self.assertContains(page, 'Talaba')
        self.assertNotContains(page, '998901234567')

    def test_write_button_for_others_only(self):
        self._result(self.ali, 8)
        self._result(self.vali, 7)
        self.client.force_login(self.ali)
        page = self.client.get(reverse('rating')).content.decode()
        self.assertIn(f'data-write="{self.vali.pk}"', page)
        self.assertNotIn(f'data-write="{self.ali.pk}"', page)

    def test_write_button_hides_when_private_chats_are_off(self):
        from core.models import SiteSettings
        from django.core.cache import cache
        settings_obj = SiteSettings.get()
        try:
            settings_obj.chat_dm_enabled = False
            settings_obj.save()
            cache.clear()
            self._result(self.vali, 7)
            self.client.force_login(self.ali)
            self.assertNotContains(self.client.get(reverse('rating')), 'data-write="')
        finally:
            settings_obj.chat_dm_enabled = True
            settings_obj.save()
            cache.clear()

    def test_dashboard_shows_the_top_of_the_rating(self):
        self._result(self.vali, 8)
        self.client.force_login(self.ali)
        self.assertContains(self.client.get(reverse('dashboard')), reverse('rating'))

    def test_rating_page_defaults_to_all_time_and_shows_all_rows(self):
        for i in range(55):
            u = User.objects.create_user(f'student{i}', password='pw')
            self._result(u, 5.0)
        self.client.force_login(self.ali)
        resp = self.client.get(reverse('rating'))
        self.assertEqual(resp.context['board']['period'], 'all')
        self.assertEqual(len(resp.context['board']['rows']), 55)

    def test_zero_and_low_scores_are_included(self):
        from .rating import exam_rating
        self._result(self.ali, 0.0)
        board = exam_rating(self.ali)
        self.assertEqual(board['total'], 1)
        self.assertEqual(board['rows'][0]['best'], 0.0)

