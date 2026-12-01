from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from re import findall, search
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.parse import urlencode, urlparse
from subprocess import check_output
from sys import argv
from zoneinfo import ZoneInfo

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
        return self.request(path, urlencode({**fields, '__RequestVerificationToken': parser.token}, doseq=True).encode())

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


def get(session, url):
    try:
        path, body = session.request(url)
        return path, unescape(body)
    except HTTPError as error:
        return error.code, unescape(error.read().decode())

def create_for(client_id, wishes, deadline='2026-12-14', **other):
    path, body = admin.post('/Orders/Create', '/Orders/Create', ClientId=client_id,
                            ExecutionAddress='Проверочный адрес', PlannedCompletionDate=deadline,
                            CustomerWishes=wishes, **other)
    assert path.startswith('/Orders/Details/'), unescape(body)[-1600:]
    return int(path.rsplit('/',1)[1])

def order_ids(**fields):
    url, html = get(admin, '/Orders?' + urlencode(fields))
    assert url == '/Orders', (url, html[:200])
    return set(map(int, findall(r'href="/Orders/Details/(\d+)"', html)))

number = sql(f'SELECT "Number" FROM "Orders" WHERE "Id"={first}')
assert order_ids(q=number) == {first}
assert first in order_ids(q='иванов')
assert order_ids(q=number.lower()) == {first}
assert 'Иванов Иван' in get(admin, '/Clients?' + urlencode({'q':'иванов'}))[1]
assert first in order_ids(q='79001112233')
assert order_ids(q='%_') == set()
assert order_ids(status='Completed') == {first}
assert order_ids(clientId=1) == {first, second, third}
assert order_ids(clientId=120) == set()
creation_today = datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat()
assert order_ids(**{'from': creation_today, 'to': creation_today}) == {first, second, third}
assert order_ids(**{'to': '2000-01-01'}) == set()
for query in ('from=garbage', 'from=2026-12-01&to=2025-12-01', 'from=0001-01-01', 'to=9999-12-31'):
    assert get(admin, '/Orders?' + query)[0] == 400
    assert get(admin, '/?' + query)[0] == 400
print('Пройдено: поиск по номеру, ФИО без учёта регистра и телефону, фильтры и проверка дат')

client_data=dict(FullName='Сидорова Мария Тестовая', Phone='+7 (921) 000-00-01',
                 Email='test@example.com', DefaultAddress='Исходный адрес')
path,_=admin.post('/Clients/Create','/Clients',forOrder='false',**client_data)
client=int(path.rsplit('/',1)[1])
new_order = create_for(client, 'Проверка новых данных клиента', deadline='2020-01-01',
                       Description='Первичное описание')
assert 'Первичное описание' in get(admin, f'/Orders/Details/{new_order}')[1]
admin.post(f'/Clients/Edit/{client}',f'/Clients/Details/{client}',**(client_data|{'DefaultAddress':'Новый адрес'}))
assert sql(f'SELECT "DefaultAddress" FROM "Clients" WHERE "Id"={client}') == 'Новый адрес'
assert sql(f'SELECT "ExecutionAddress" FROM "Orders" WHERE "Id"={new_order}') == 'Проверочный адрес'
_, html=admin.post(f'/Clients/Delete/{client}',f'/Clients/Details/{client}')
assert 'Удаление доступно для клиентов без заказов' in unescape(html)
unused_path,_=admin.post('/Clients/Create','/Clients',forOrder='true',**client_data)
unused=int(sql('SELECT MAX("Id") FROM "Clients"'))
assert unused_path == '/Orders/Create'
admin.post(f'/Clients/Delete/{unused}',f'/Clients/Details/{unused}')
assert not sql(f'SELECT "Id" FROM "Clients" WHERE "Id"={unused}')
order_post(new_order,'Edit',ExecutionAddress='Исправленный адрес',PlannedCompletionDate='2020-01-01',
           CustomerWishes='Обновлённые пожелания', Description='Обновлённое описание')
assert sql(f'SELECT "ExecutionAddress" FROM "Orders" WHERE "Id"={new_order}') == 'Исправленный адрес'
assert sql(f'SELECT "Description" FROM "Orders" WHERE "Id"={new_order}') == 'Обновлённое описание'
assert order_ids(q=number) == {first}
assert order_ids(q='+7 (921) 000-00-01') == {new_order}
print('Пройдено: создание и изменение клиента, удаление только без заказов и редактирование заказа', flush=True)

def employee(login, roles):
    admin.post('/Employees/Create','/Employees',FullName=f'Сотрудник {login}',Phone='123456',
               Login=login,Password='ExtraWorker2026',Roles=roles)
    return int(sql(f"""SELECT "Id" FROM "Employees" WHERE "Login"='{login}'"""))
primary_id = assignment(new_order,'MeasurementAndApproval')
multi_id = employee('extra1',('Measurer','ProductionWorker'))
second_id = employee('extra2','Measurer')
stage_id = int(sql(f"""SELECT "Id" FROM "OrderStages" WHERE "OrderId"={new_order} AND "Type"='MeasurementAndApproval'"""))
extra1,extra2=[Session(login,'ExtraWorker2026') for login in ('extra1','extra2')]
admin.post(f'/Orders/Assign/{new_order}',f'/Orders/Details/{new_order}',stageId=stage_id,employeeId=multi_id)
extra_assignment=int(sql(f'SELECT "Id" FROM "EmployeeAssignments" WHERE "OrderStageId"={stage_id} AND "EmployeeId"={multi_id}'))
assert get(extra2,f'/Assignments/Details/{extra_assignment}')[0]==404
assert get(extra1,'/Orders')[0]==403
assert get(extra1, f'/Assignments/Details/{extra_assignment}')[0] == f'/Assignments/Details/{extra_assignment}'
admin.post(f'/Orders/Assign/{new_order}',f'/Orders/Details/{new_order}',stageId=stage_id,employeeId=second_id,replaceId=extra_assignment)
replacement=int(sql(f'SELECT "Id" FROM "EmployeeAssignments" WHERE "OrderStageId"={stage_id} AND "EmployeeId"={second_id}'))
assert sql(f'SELECT "Status" FROM "EmployeeAssignments" WHERE "Id"={extra_assignment}')=='Cancelled'
assert get(extra1,f'/Assignments/Details/{extra_assignment}')[0]==404
assert get(extra2,f'/Assignments/Details/{replacement}')[0] == f'/Assignments/Details/{replacement}'
primary_url = f'/Assignments/Details/{primary_id}'
assert get(measurer, primary_url)[0] == primary_url
assert 'Обновлённое описание' in get(measurer, primary_url)[1]
assert new_order in order_ids(employeeId=second_id)
print('Пройдено: одновременные исполнители, ручная замена, изоляция чужих назначений и фильтр по исполнителю', flush=True)

admin.post(f'/Employees/ChangeActivity/{second_id}','/Employees',active='false')
assert get(extra2,f'/Assignments/Details/{replacement}')[0]=='/Account/Login'
assert get(Session('extra2','ExtraWorker2026'),'/Assignments')[0]=='/Account/Login'
admin.post(f'/Employees/ChangeRoles/{multi_id}','/Employees',roles='ProductionWorker')
measurer_id = sql("""SELECT "Id" FROM "Employees" WHERE "Login"='measurer1'""")
admin.post(f'/Employees/ChangeActivity/{measurer_id}', '/Employees', active='false')
assert status(new_order)=='New' and stage(new_order,'MeasurementAndApproval')=='WaitingForAssignee'
assert order_ids(waiting='true')=={new_order}
assert get(measurer,f'/Assignments/Details/{primary_id}')[0]=='/Account/Login'
admin.post(f'/Employees/ChangeRoles/{multi_id}','/Employees',roles=('Measurer','ProductionWorker'))
assert status(new_order)=='MeasurementAndApproval'
reassigned=sql(f"""SELECT "Id" FROM "EmployeeAssignments" WHERE "OrderStageId"={stage_id} AND "Status"='Assigned'""")
assert get(extra1,f'/Assignments/Details/{reassigned}')[0]==f'/Assignments/Details/{reassigned}'
print('Пройдено: отключение сессии, очередь при отсутствии замерщика и переназначение после изменения ролей', flush=True)

worker_post(extra1, reassigned, 'Accept')
worker_post(extra1, reassigned, 'Measurement', PlannedDate='2026-12-02', complete='false')
worker_post(extra1, reassigned, 'Measurement', PlannedDate='2026-12-03', complete='false', newVisit='true')
assert sql(f'SELECT count(*) FROM "Measurements" WHERE "OrderId"={new_order}') == '2'
worker_post(extra1, reassigned, 'Measurement', ActualDate='2026-12-03', RoomDimensions='3 × 4 м', complete='true')
assert sql(f'SELECT "Status" FROM "EmployeeAssignments" WHERE "Id"={reassigned}') == 'Accepted'
worker_post(extra1, reassigned, 'Measurement', ActualDate='2026-12-02', RoomDimensions='2 × 4 м', complete='true')
assert sql(f'SELECT "Status" FROM "EmployeeAssignments" WHERE "Id"={reassigned}') == 'Completed'
print('Пройдено: два замера у одного заказа и завершение назначения после обоих выездов')


child=create_for(1,'Доработка существующего заказа',ParentOrderId=first,SubOrderReason='Defect')
assert sql(f'SELECT "ParentOrderId" FROM "Orders" WHERE "Id"={child}')==str(first)
assert f'/Orders/Details/{child}' in get(admin,f'/Orders/Details/{first}')[1]
order_post(child,'Item',FurnitureType='Шкаф',Name='Фасад',Quantity=1,Width=200,Height=300,Depth=20,Material='МДФ',Color='Белый')
order_post(child,'Price',cost=1000)
for kind in ('MeasurementAndApproval','Production','Delivery','Assembly'):
    order_post(child,'Skip',type=kind,reason='Не требуется для данного заказа')
    assert stage(child,kind)=='Skipped', (kind, stage(child,kind))
assert status(child)=='AwaitingPayment'
order_post(child,'Payment',amount=1250,type='Receipt',method='Transfer')
assert status(child)=='Completed' and status(first)=='Completed'
assert 'Переплата' in get(admin,f'/Orders/Details/{child}')[1]
assert sql(f'SELECT SUM("Amount") FROM "Payments" WHERE "OrderId"={first}')=='10000.00'
assert sql(f'SELECT SUM("Amount") FROM "Payments" WHERE "OrderId"={child}')=='1250.00'
print('Пройдено: подзаказ с независимой стоимостью, пропуск неприменимых этапов, платёж и переплата', flush=True)

_, overview = get(admin,'/?' + urlencode({'from':creation_today,'to':creation_today}))
def dashboard_row(label):
    row=search(fr'<tr><th scope="row">{label}</th><td[^>]*>(.*?)</td><td[^>]*>(.*?)</td></tr>', overview)
    assert row, label
    return tuple(''.join(v.split()) for v in row.groups())
summary = search(r'>Всего заказов</a></dt><dd>(\d+)</dd>', overview)
assert summary and int(summary[1]) == len({first, second, third, child, new_order})
assert dashboard_row('Просрочены')==('1','0')
assert dashboard_row('Поступления за период')==('20000,00₽','1250,00₽')
assert dashboard_row('Возвраты за период')==('1000,00₽','0,00₽')
assert dashboard_row('Текущая задолженность')==('0,00₽','0,00₽')
print('Пройдено: отдельная статистика заказов и подзаказов, платежи по дате и просрочка', flush=True)
