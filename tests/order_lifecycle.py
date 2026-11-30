from html import unescape
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.parse import urlencode, urlparse
from subprocess import check_output
from sys import argv

BASE, socket_dir = argv[1:]
DB = ['psql', '-XAt', '-v', 'ON_ERROR_STOP=1', '-h', socket_dir, '-p', '5432',
      '-U', 'workshop', '-d', 'furniture_test']

def sql(query):
    return check_output([*DB, '-c', query], text=True).strip()

class Page(HTMLParser):
    token = None
    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'input' and values.get('name') == '__RequestVerificationToken':
            self.token = values['value']

class Session:
    def __init__(self, login, password):
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.post('/Account/Login', '/Account/Login', login=login, password=password)

    def request(self, path, data=None):
        with self.opener.open(Request(BASE + path, data=data), timeout=10) as response:
            return urlparse(response.url).path, response.read().decode()

    def post(self, path, from_page, **fields):
        parser = Page()
        _, body = self.request(from_page)
        parser.feed(body)
        assert parser.token, from_page
        return self.request(path, urlencode({**fields, '__RequestVerificationToken': parser.token}).encode())

admin = Session('admin', 'AdminDemo2026')
measurer, producer, courier, assembler = [Session(login, 'WorkerDemo2026') for login in ['measurer1','production1','courier1','assembler1']]

def create(wishes):
    path, _ = admin.post('/Orders/Create', '/Orders/Create', ClientId=1, ExecutionAddress='Тестовый адрес', PlannedCompletionDate='2026-12-14', CustomerWishes=wishes)
    assert path.startswith('/Orders/Details/'), path
    return int(path.rsplit('/', 1)[-1])

def status(order):
    return sql(f'SELECT "Status" FROM "Orders" WHERE "Id"={order}')

def stage(order, kind):
    return sql(f"""SELECT "Status" FROM "OrderStages" WHERE "OrderId"={order} AND "Type"='{kind}'""")

def assignment(order, kind):
    return sql(f"""SELECT a."Id" FROM "EmployeeAssignments" a JOIN "OrderStages" s ON s."Id"=a."OrderStageId" WHERE s."OrderId"={order} AND s."Type"='{kind}'""")

def order_post(order, action, **fields):
    return admin.post(f'/Orders/{action}/{order}', f'/Orders/Details/{order}', **fields)

def worker_post(worker, job, action, **fields):
    return worker.post(f'/Assignments/{action}/{job}', f'/Assignments/Details/{job}', **fields)

def measure(order):
    job = assignment(order, "MeasurementAndApproval")
    worker_post(measurer, job, 'Accept')
    worker_post(measurer, job, 'Item', FurnitureType='Шкаф', Name='Шкаф', Quantity=1, Width=800, Height=1800, Depth=500, Material='МДФ', Color='Белый')
    worker_post(measurer, job, 'Measurement', ActualDate='2026-11-30', RoomDimensions='3 x 4 м', complete='true')
    order_post(order, 'Agree', cost=10000)
    assert status(order) == 'InProduction' and stage(order, 'MeasurementAndApproval') == 'Completed'

def make_and_deliver(order):
    item = sql(f'SELECT "Id" from "OrderItems" WHERE "OrderId"={order}')
    job = assignment(order, "Production")
    worker_post(producer, job, 'Accept')
    worker_post(producer, job, 'Element', itemId=item, name='Панель', quantity=2)
    element = sql(f'SELECT "Id" FROM "ProductElements" WHERE "OrderItemId"={item}')
    worker_post(producer, job, 'Progress', elementId=element, quantity=1)
    returned, body = worker_post(producer, job, 'Work', complete='true')
    assert returned == f'/Assignments/Details/{job}' and 'Осталось выполнить' in unescape(body) and status(order) == 'InProduction' and stage(order, 'Production') == 'InProgress'
    worker_post(producer, job, 'Progress', elementId=element, quantity=2)
    worker_post(producer, job, 'Work', complete='true')
    assert status(order) == 'ReadyForDelivery' and stage(order, 'Production') == 'Completed'
    job = assignment(order, "Delivery")
    worker_post(courier, job, 'Accept')
    assert status(order) == 'Delivery'
    worker_post(courier, job, 'Progress', elementId=element, quantity=1)
    _, body = worker_post(courier, job, 'Work', complete='true')
    assert 'Осталось выполнить' in unescape(body) and stage(order, 'Delivery') == 'InProgress'
    worker_post(courier, job, 'Progress', elementId=element, quantity=2)
    worker_post(courier, job, 'Work', complete='true')
    assert stage(order, 'Delivery') == 'Completed' and stage(order, 'Assembly') == 'Assigned'
    assert status(order) == 'Delivery', 'До начала сборки должен сохраняться статус «Доставка»'
    job = assignment(order, "Assembly")
    worker_post(assembler, job, 'Accept')
    assert status(order) == 'Assembly' and stage(order, 'Assembly') == 'InProgress'
    worker_post(assembler, job, 'Progress', elementId=element, quantity=1)
    _, body = worker_post(assembler, job, 'Work', complete='true')
    assert 'Осталось выполнить' in unescape(body) and stage(order, 'Assembly') == 'InProgress'
    worker_post(assembler, job, 'Progress', elementId=element, quantity=2)
    worker_post(assembler, job, 'Work', complete='true')
    assert stage(order, 'Assembly') == 'Completed'

assert sql('SELECT count(*) FROM "Orders"') == '0', 'Тест требует пустой базы'
first, second = create('Проверка заказа с задолженностью'), create('Проверка очереди и предоплаты')
assert status(first) == 'MeasurementAndApproval' and stage(first, 'MeasurementAndApproval') == 'Assigned' and assignment(first, "MeasurementAndApproval")
assert status(second) == 'New' and stage(second, 'MeasurementAndApproval') == 'WaitingForAssignee' and not assignment(second, "MeasurementAndApproval")
print('Пройдено: создание заказа с замерщиком и без свободного замерщика')
measure(first)
assert status(second) == 'MeasurementAndApproval' and assignment(second, "MeasurementAndApproval")
print('Пройдено: согласование и назначение замерщика следующему заказу из очереди')
make_and_deliver(first)
assert status(first) == 'AwaitingPayment'
print('Пройдено: проверки готовности, переход к сборке после принятия задания и ожидание оплаты')
order_post(first, 'Payment', amount=4000, type='Receipt', method='Cash')
assert status(first) == 'AwaitingPayment'
order_post(first, 'Payment', amount=6000, type='Receipt', method='Cash')
assert status(first) == 'Completed'
print('Пройдено: частичная оплата оставляет долг, последующая доплата завершает заказ')
measure(second)
order_post(second, 'Payment', amount=10000, type='Receipt', method='Cash')
assert status(second) == 'InProduction'
make_and_deliver(second)
assert status(second) == 'Completed'
print('Пройдено: полная предоплата завершает заказ после сборки')
third = create('Проверка отмены')
assert status(third) == 'MeasurementAndApproval'
order_post(third, 'Cancel', reason='Отмена по заявлению клиента')
assert status(third) == 'Cancelled'
assert sql(f"""SELECT count(*) FROM "EmployeeAssignments" WHERE "Id"={assignment(third, "MeasurementAndApproval")} AND "Status"='Cancelled'""") == '1'
assert sql(f'SELECT count(*) FROM "ChangeHistory" WHERE "OrderId"={third}') != '0'
print('Пройдено: отмена сохраняет историю и освобождает замерщика')
order_post(first, 'Cancel', reason='Попытка отмены после закрытия')
assert status(first) == 'Completed'
print('Пройдено: завершённый заказ нельзя отменить')
order_post(second, 'Payment', amount=1000, type='Refund', method='Cash')
assert status(second) == 'AwaitingPayment'
print('Пройдено: возврат после полного расчёта восстанавливает задолженность')
order_post(second, 'Cancel', reason='Отмена заказа с долгом')
assert status(second) == 'Cancelled'
assert sql(f'SELECT count(*) FROM "Payments" WHERE "OrderId"={second}') == '2'
print('Пройдено: отмена заказа с долгом сохраняет платежи')
