"""Synthetic regression at the real handler/outbox boundary, not only classifier scores."""
import unittest
from qa import test_intelligent_memory as memory_fixture
from qa import test_archive_search as search_fixture
from journal_nlp import classify
from search_matching import rank
from archive_search import normalize


class PragmaticsTest(unittest.TestCase):
    def test_contrastive_cases_both_roles_and_all_modes(self):
        negative=('Сходи нахуй','Да пошло оно нахуй','Ну ты даёшь','Отстань уже','Да хоть завтра',
                  'Хз, подумаю ещё','Может, завтра сделаю','Как-нибудь отправлю','Посмотрим, что получится',
                  'Катись к черту','Проваливай нафиг','Ага щас, отправлю документы',
                  'Может, отправлю договор завтра','Может заплачу за интернет')
        for text in negative:
            for role in ('owner','peer'):
                for mode in ('strict','balanced','extended'):
                    with self.subTest(text=text,role=role,mode=mode):
                        self.assertEqual(classify(text,role,mode=mode).decision,'ignore')
        for role,text in [('owner','Заебался, завтра оплачу сервер'),('peer','Блять, не забудь купить молоко'),
                          ('peer','Убей уже этот баг'),('owner','Завтра точно отправлю отчёт')]:
            self.assertEqual(classify(text,role).decision,'create',text)


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.f=memory_fixture.MemoryTest('test_undated_request_owner_commitment_and_peer_delegation');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.clear()

    def test_multi_turn_assignment_and_deadline_are_one_task(self):
        for sender,text in [(22,'Завтра нужно отправить презентацию'),(11,'Я возьму на себя'),(22,'Давай к 18:00'),(11,'Договорились')]:
            self.f.now+=1;self.f.send(text,sender=sender)
        rows=self.f.tasks();self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['assignee'],'owner');self.assertEqual(rows[0]['status'],'SCHEDULED')
        from datetime import datetime
        from zoneinfo import ZoneInfo
        due=datetime.fromtimestamp(rows[0]['due'],ZoneInfo('Europe/Moscow'))
        self.assertEqual((due.day,due.hour),(1,18))

    def test_pragmatic_exclusion_cannot_create_or_mutate_task(self):
        self.f.send('Отправь отчёт завтра')
        original=self.f.tasks()[0].copy();self.f.clear()
        for i,t in enumerate(('Сходи нахуй','Да хоть завтра','Может, завтра сделаю','Отстань уже'),30):
            self.f.send(t,mid=i)
        self.assertEqual(self.f.tasks(),[original]);self.assertEqual(self.f.jobs(),[])

    def test_emotional_commitment_is_preserved_without_assigning_peer_promise(self):
        self.f.send('Заебался, завтра оплачу сервер',sender=11)
        self.assertEqual(len(self.f.tasks()),1)
        self.f.send('Заебался, завтра оплачу интернет',sender=22,mid=20)
        self.assertEqual(len(self.f.tasks()),1)

    def test_uncertain_clause_does_not_remove_independent_request(self):
        self.f.send('Может, отправлю договор завтра; проверь сервер',sender=22)
        self.assertEqual(len(self.f.tasks()),1)
        self.assertIn('проверь сервер',self.f.tasks()[0]['body'].lower())

    def test_ambiguous_nouns_do_not_become_extra_predicates(self):
        self.f.send('Назначь встречу с преподавателем')
        self.assertEqual(len(self.f.tasks()),1)
        self.f.send('Рад вызову мастера',sender=11,mid=20)
        self.assertEqual(len(self.f.tasks()),1)

    def test_different_chat_or_peer_acceptance_cannot_take_owner_task(self):
        self.f.send('Завтра нужно отправить презентацию')
        self.f.send('Я возьму на себя',sender=22,mid=20)
        self.assertEqual(self.f.tasks()[0]['assignee'],'unknown')
        self.f.send('Я возьму на себя',sender=11,chat=33,mid=21)
        self.assertEqual(self.f.tasks()[0]['assignee'],'unknown')

    def test_indefinite_particle_is_not_an_imperative_action(self):
        for mid,text in enumerate(('Как-нибудь перезагружу резервный роутер',
                'Как-нибудь подпишу договор через час','Ну, слушай это смешно'),30):
            self.f.send(text,sender=11 if mid<32 else 22,mid=mid)
        self.assertEqual(self.f.tasks(),[]);self.assertEqual(self.f.jobs(),[])

    def test_disclaimed_commitment_scope_survives_adversative_conjunction(self):
        self.f.send('Не обещаю, но закажу тестовый датчик завтра',sender=11)
        self.assertEqual(self.f.tasks(),[]);self.assertEqual(self.f.jobs(),[])
        self.f.send('Не обещаю; проверь тестовый датчик завтра',sender=22,mid=20)
        self.assertEqual(len(self.f.tasks()),1)

    def test_reported_speech_inflections_preserve_scope_before_segmentation(self):
        for mid,text in enumerate(('В фильме сказали: перезапусти сервер завтра',
                'В книге написали: отправь письмо проверь архив','Ну давайте, до скорого'),30):
            self.f.send(text,mid=mid)
        self.assertEqual(self.f.tasks(),[]);self.assertEqual(self.f.jobs(),[])

    def test_indirect_impersonal_polite_request_keeps_second_person(self):
        for text in ('Не затруднит тебя проверить договор?', 'Не затруднит вас распечатать заявление?'):
            self.assertEqual(classify(text,'peer').decision,'create')
            self.assertEqual(classify(text,'owner').decision,'ignore')
        for text in ('Не затруднит его проверить договор?', 'Не затруднит тебя не отправлять договор?'):
            self.assertEqual(classify(text,'peer').decision,'ignore')


class SearchV3Test(unittest.TestCase):
    setUp=search_fixture.SearchTest.setUp
    message=search_fixture.SearchTest.message
    command=search_fixture.SearchTest.command
    grant=search_fixture.SearchTest.grant
    drain=search_fixture.SearchTest.drain

    def test_morphology_and_misspelling_are_found(self):
        self.message(1,text='Передал преподавателю документы по проектам')
        for query in ('преподаватель документ проект','докумнеты','преподаватлю'):
            self.command('/search '+query)
            self.assertIn('Передал преподавателю','\n'.join(self.drain()),query)

    def test_short_tokens_and_unrelated_documents_do_not_fuzzy_match(self):
        self.message(1,text='Это маленький кот')
        self.command('/search кит');self.assertNotIn('маленький кот','\n'.join(self.drain()))
        self.command('/search разработка');self.assertNotIn('маленький кот','\n'.join(self.drain()))

    def test_exact_then_morph_then_fuzzy_ranking_and_unique_pages(self):
        self.message(1,text='документ')
        self.message(2,text='документами')
        self.message(3,text='докумнет')
        self.message(4,text='ещё документ')
        self.command('/search документ');first='\n'.join(self.drain())
        self.assertLess(first.index('№1'),first.index('№2'))
        self.assertNotIn('докумнет',first)
        self.command('/search_next');second='\n'.join(self.drain());self.assertIn('докумнет',second)
        self.assertNotIn('ещё документ',second)

    def test_revocation_between_ranked_pages_discards_content(self):
        for i in range(1,6):self.message(i,text='Документ для преподавателя')
        self.command('/search документы');self.drain()
        self.command('/archive_delete 22');self.drain()
        self.command('/search_next');self.assertNotIn('Документ для преподавателя','\n'.join(self.drain()))

    def test_match_quality_order_and_yo(self):
        self.assertEqual(rank('ёлка','ЁЛКА',normalize('ЁЛКА')),(1,0))
        self.assertEqual(rank('документ','документ',normalize('документ')),(0,0))
        self.assertEqual(rank('документ','документами',normalize('документами')),(1,0)) # substring compatibility
        self.assertEqual(rank('пришёл','приду',normalize('приду')),(2,0))
        self.assertEqual(rank('докумнет','документ',normalize('документ')),(3,1))

if __name__=='__main__':unittest.main()
