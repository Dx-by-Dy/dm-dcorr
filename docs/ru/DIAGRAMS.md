# Диаграммы

Ситуации из [ARCHITECTURE.md](ARCHITECTURE.md) в картинках, каждая с тестами, которые её покрывают. Термины — в
[глоссарии](ARCHITECTURE.md#глоссарий); тесты описаны в [TESTS.md](TESTS.md) и лежат в [`tests/`](../../tests).
`tools/check-docs.py` проверяет, что каждая диаграмма здесь разбирается.

## История одного чанка

Что держит устройство на каждом шаге жизни чанка и что оставляет крах в этом месте? Чанк A полосы S из 2 + 1, с B и
её чётностью P, D = 0, B записан и синхронизирован раньше. Каждая строка таблицы — состояние на нижнем устройстве
после её шага.

1. Раньше: A никогда не записан.
2. A1 записан сверху, сразу завершён в кэше ([Путь записи](#путь-записи)).
3. A1 записан обратно: бит S установлен в журнале, ведущая копия, затем данные; старый A взят как нули, не читается
   ([Read-modify-write и элемент чётности](#read-modify-write-и-элемент-чётности)).
4. P записана обратно, по возрасту или для flush.
5. Синхронизация ([Синхронизация](#синхронизация)): бит A, замыкающая копия, бит S очищен.
6. A2 записан поверх A1 и записан обратно: бит S установлен, A1 прочитан и проверен, ведущая копия, затем данные.
7. Крах до P. При первом resume S помечена и пересчитана: A2 прочитан и проверен по своей ведущей копии, P вычислена
   и записана ([Журнал грязных полос](#журнал-грязных-полос), [Операция над полосой](#операция-над-полосой));
   следующая синхронизация очищает бит S.
8. B повреждён: чтение B восстанавливает B0 по A2 и P, CRC B его принимает, чтение его получает, и B0 пишется на
   место ([Восстановление при чтении](#восстановление-при-чтении)).

| Шаг | A | Ведущая копия | Замыкающая копия | Бит A | Бит S | P кодирует | A после краха здесь |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1. Никогда не записан | Ничего | Нули | Нули | Очищен | Очищен | Нули, B0 | Нули |
| 2. В кэше | Ничего | Нули | Нули | Очищен | Очищен | Нули, B0 | Нули |
| 3. Записан обратно | A1 | A1 | Нули | Очищен, установлен в RAM | Установлен | Нули, B0; дельта A1 в её элементе | Нули, так как его бит очищен; S пересчитана |
| 4. P записана обратно | A1 | A1 | Нули | Очищен | Установлен | A1, B0 | Нули; S пересчитана |
| 5. Синхронизирован | A1 | A1 | A1 | Установлен | Очищен | A1, B0 | A1 |
| 6. Перезаписан | A2 | A2 | A1 | Установлен | Установлен | A1, B0; дельта A2 в её элементе | A1 или A2, каждый сектор — какой принимает копия |
| 7. Крах, пересчёт | A2 | A2 | A1 | Установлен | Установлен, затем очищен | A2, B0 | A2 |
| 8. B восстановлен | A2 | A2 | A1 | Установлен | Очищен | A2, B0 | A2 |

Ни на одном шаге чётность, которая не совпадает с данными, не остаётся при очищенном бите своей полосы: после шагов 3
и 6 журнал прикрывает S, пока за данными не последует P. Без бита, установленного до записи шага 6, крах шага 7
оставил бы P от A1 при чистой S, и шаг 8 восстановил бы неверный B, который отвергает его CRC:
[контрдиаграмма](PROTOCOL.md#обратная-запись-раньше-журнала). Если бы B был повреждён между крахом и пересчётом, P,
ещё от A1, дала бы неверный B, который отвергают обе копии его CRC: чтение отказывает, а пересчёт, встретив
повреждённый B, оставляет S застрявшей. При одной чётности крах и повреждение в одной полосе до её пересчёта — это
два отказа; пересчёт идёт сразу при первом resume, чтобы это время было коротким.

## Стек

```mermaid
flowchart TB
    fs["Файловая система или приложение"]
    subgraph driver["dm-dcorr"]
        map["dcorr_map: ждёт, если должен, но никогда собственного нижнего bio"]
        cache["Кэш: 64 MiB грязных чанков"]
        worker["Воркер: обратная запись, чётность, flush, discard, восстановления"]
        ppool["Пул чётности и чётность новых данных"]
        meta["Метаданные в RAM: 32 области, обе копии"]
        bitmaps["Битовые карты в RAM: записанных чанков, грязных полос"]
        reads["io_wq: нижние чтения и задания, работа с CRC"]
    end
    lower["Нижнее устройство, отформатированное dcorrsetup"]
    fs -- "bio, разрезанные device mapper по чанкам в 4 KiB" --> map
    map -- "записи, завершаются сразу" --> cache
    map -- "чтения чанков не из кэша" --> reads
    map -- "flush, FUA, discard" --> worker
    reads -- "стирание: к восстановлению" --> worker
    worker --> cache
    worker --> ppool
    worker -- "задания" --> reads
    reads --> meta
    worker --> bitmaps
    map -. "чанк никогда не записан: нули" .-> bitmaps
    reads -- "данные, чётность и ведущие метаданные" --> lower
    worker -- "flush, замыкающие метаданные, битовые карты, журнал" --> lower
```

Покрыто всем набором; от начала до конца — [`test_data.py`](../../tests/test_data.py) (`test_roundtrip`,
`test_random_writes_match_a_reference_copy`), [`test_filesystem.py`](../../tests/test_filesystem.py) и
[`test_fio.py`](../../tests/test_fio.py).

## Формат

Как нижнее устройство держит данные, их чётность и их метаданные? Уровень за уровнем, при умолчаниях: группы по 1
GiB, c = 32 колонки, из них m = 2 под чётность, u = 128.

Устройство: группы одного размера, в начале каждой — заголовок.

```mermaid
block-beta
    columns 4
    g0["группа 0"] g1["группа 1"] gd["..."] gl["группа G - 1, может быть короткой"]
```

Группа: её заголовок, затем c колонок по L = 8 целых регионов; последние m колонок держат чётность.

```mermaid
block-beta
    columns 6
    h["заголовок, 1 MiB: суперблок, битовые карты записанных чанков и грязных полос"]:6
    c0["колонка 0: регионы 0–7"] c1["колонка 1: регионы 8–15"] cd["..."] c29["колонка 29: регионы 232–239"] p0["колонка 30: чётность"] p1["колонка 31: чётность"]
```

Регион: замыкающая копия метаданных предыдущего региона, собственная ведущая копия, затем его R слотов, которые
единицы чередования режут с начала: R = 991 — это 7 единиц по 128 и последняя из 95 (R mod u). Единица никогда не
пересекает ни границу региона, ни границу блока метаданных.

```mermaid
block-beta
    columns 5
    t["замыкающая копия региона i - 1, 128 секторов"] l["ведущая копия региона i, 128 секторов"] u0["единица 0: слоты 0–127"] ud["единицы 1–6"] u7["единица 7: слоты 896–990"]
```

Band: регионы одного номера, по одному в каждой колонке. Здесь встречаются проверка и восстановление. Сверху вниз по
колонке читается регион: его слоты, проверяемые его собственными метаданными. Поперёк, по строке, — полоса: слоты
одного смещения в каждом регионе band, восстанавливаемые друг по другу. Так регион держит по одному члену каждой из
своих R полос, а полоса имеет по одному члену в каждом из c регионов своего band, и каждый проверяется метаданными
своего региона.

Логические чанки заполняют band единица за единицей, по единице чередования в каждой колонке данных по очереди (D45),
так что k × u соседних логических чанков заполняют u целых полос.

```mermaid
block-beta
    columns 6
    space h0["регион колонки 0"] h1["регион колонки 1"] hd["..."] h29["регион колонки 29"] hp["регионы колонок 30, 31"]
    m["метаданные"] m0["его CRC, 2 копии"] m1["его CRC, 2 копии"] md["..."] m29["его CRC, 2 копии"] mp["их CRC, 2 копии"]
    u0["единица 0: полосы 0–127"] a0["чанки 0–127"] a1["чанки 128–255"] ad["..."] a29["чанки 3712–3839"] ap["P и Q"]
    u1["единица 1: полосы 128–255"] b0["чанки 3840–3967"] b1["чанки 3968–4095"] bd["..."] b29["чанки 7552–7679"] bp["P и Q"]
    un["единицы 2–6"] n0["..."] n1["..."] nd["..."] n29["..."] np["..."]
    u7["единица 7: полосы 896–990"] c0["чанки 26880–26974"] c1["чанки 26975–27069"] cd["..."] c29["чанки 29635–29729"] cp["P и Q"]
```

Почему u — не R: запись подряд заполняет целые полосы, только когда записала k × u чанков, а их чётность собирается,
только если они помещаются в кэш и в пул чётности между двумя синхронизациями. При u = R band — это 116 MiB данных
при 30 + 2, больше кэша в 64 MiB, и запись подряд всё равно стоила 3,1 своих данных, как и без чередования; при u =
128 это 15 MiB, и цена упала до 1,13 (D45, измерено). Регионы по u слотов дали бы то же самое, но при замыкающей
копии в следующем регионе сблизили бы две копии метаданных до 0,5 MiB вместо 4 MiB, так что один повреждённый
диапазон забрал бы обе; раскладки этапа 2, которые ставят замыкающую копию отдельно, — в D46. Цена малого u в том,
что чтение подряд меняет колонку каждые u чанков, на HDD это seek; её измерит первый базовый замер. R не кратно u,
так как R — это наибольшее число слотов, которое помещается в регион колонки: регионы по 896 слотов, 7 единиц,
оставили бы десятую часть группы неиспользованной. При 31 колонке, 29 + 2, R было бы 1024, 8 единиц, без остатка;
выбор c — дело этапа 2 (D46).

Блок метаданных: 4 KiB одной копии, записи 64 соседних слотов, по 8 в секторе; запись — это 8 CRC чанка, по одному на
сектор.

```mermaid
block-beta
    columns 4
    e0["запись слота 0, 64 байта"] e1["запись слота 1"] ed["..."] e63["запись слота 63"]
    crc["запись: CRC сектора 0, CRC сектора 1, ..., CRC сектора 7, по 8 байт"]:4
```

Покрыто [`test_data.py`](../../tests/test_data.py): `test_capacity_excludes_metadata_and_parity`,
`test_layout_of_the_chunks_at_the_borders`, `test_data_lands_at_the_layout_position`,
`test_metadata_is_written_outside_the_data`; [`test_superblock.py`](../../tests/test_superblock.py):
`test_dcorrsetup_gives_the_layout_of_the_tests`, `test_every_region_lies_where_the_layout_says`,
`test_data_never_lands_in_the_parity_columns_nor_outside_the_regions`,
`test_the_header_of_every_group_holds_its_superblock_and_bitmaps`. В драйвере: `src/dcorr-format.h`:
`dcorr_layout_compute`; `src/layout.h`: `layout_slot`, `layout_slot_logical`.

## Выбор суперблока

```mermaid
flowchart TD
    start(["Конструктор"]) --> read0["Прочитать суперблок группы 0"]
    read0 --> valid0{"Годен?"}
    valid0 -- да --> read1["Прочитать группу 1 по размеру группы, записанному в нём"]
    valid0 -- нет --> probe["Перебрать начало группы 1 для каждого размера, от 4 GiB вниз до 16 MiB: побеждает первая годная копия, так как больший размер попадает на заголовок формата, меньший — в данные группы 0"]
    read1 --> pick{"Годные копии"}
    probe --> pick
    pick -- "ни одной" --> refuse(["Отказать таблице"])
    pick -- "одна или две" --> take["Взять годную с большим поколением, предупредить о другой"]
    take --> checks{"Размер нижнего устройства и длина таблицы как при форматировании?"}
    checks -- нет --> refuse
    checks -- да --> claim{"Другое устройство драйвера с тем же UUID, не reload этого?"}
    claim -- да --> refuse
    claim -- нет --> resume(["Первый resume: забрать битовую карту, которую заменённая таблица не смогла записать, или прочитать заголовок каждой группы, проверить суперблоки со 2-го, загрузить битовую карту"])
```

Покрыто [`test_superblock.py`](../../tests/test_superblock.py): `test_a_device_without_a_superblock_is_refused`,
`test_one_damaged_copy_is_covered_by_the_other`, `test_both_damaged_copies_are_refused`,
`test_group_1_is_found_for_each_size_when_group_0_is_damaged`,
`test_a_superblock_stored_as_data_does_not_win_the_probe`, `test_the_copy_with_the_larger_generation_is_taken`,
`test_a_device_of_another_size_is_refused`, `test_a_wrong_field_in_both_copies_is_refused`;
[`test_target.py`](../../tests/test_target.py): `test_a_length_other_than_the_capacity_is_rejected`,
`test_a_second_device_on_the_same_lower_device_is_refused`, `test_a_copy_of_a_lower_device_in_use_is_refused`,
`test_two_targets_of_one_table_on_one_lower_device_are_refused`;
[`test_lifecycle.py`](../../tests/test_lifecycle.py): `test_table_reload_under_load`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_the_superblock_of_every_other_group_is_checked`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_a_reload_after_a_failed_suspend_takes_the_bitmap_of_the_old_table`.

## Путь записи

```mermaid
sequenceDiagram
    participant Up as Верхний уровень
    participant Map as dcorr_map
    participant Cache as Кэш
    participant W as Воркер
    participant Low as Нижнее устройство
    Up->>Map: запись чанка или некоторых его секторов
    Map->>Cache: копия в элемент чанка
    Map-->>Up: сразу завершить
    Note over W: позже: по возрасту, под давлением, для flush, записи FUA, suspend
    W->>Cache: выбрать элемент и его соседей, теперь они под обратной записью
    W->>W: ждать чтений в полёте, барьер и согласование, если нужно
    W->>W: выбрать путь каждой полосы
    opt бит полосы очищен в журнале
        W->>Low: блок журнала с FUA, с ожиданием
    end
    W->>Low: read-modify-write, отложенная запись или операция над полосой
    Note over W,Low: каждая: ведущий блок метаданных с FUA, затем данные
    W->>Cache: освободить элемент, при первой обратной записи установить его бит в RAM
    Note over W,Low: чётность следует из своего элемента, замыкающая копия и бит — со следующей синхронизацией
```

Чётность обратной записи: [Каким путём идёт обратная запись](#каким-путём-идёт-обратная-запись), [Read-modify-write и
элемент чётности](#read-modify-write-и-элемент-чётности), [Операция над полосой](#операция-над-полосой), [Отложенная
чётность и догон](#отложенная-чётность-и-догон); журнал: [Журнал грязных полос](#журнал-грязных-полос). Покрыто
[`test_cache.py`](../../tests/test_cache.py): `test_a_write_reaches_the_lower_device_on_a_flush`,
`test_dirty_data_is_written_back_by_age`, `test_a_partial_chunk_writes_only_its_sectors`,
`test_writes_larger_than_the_cache_wait_for_free_entries`, `test_a_write_back_waits_for_a_read_in_flight`;
[`test_crash.py`](../../tests/test_crash.py): `test_the_leading_copy_is_durable_before_the_data`;
[`test_metadata.py`](../../tests/test_metadata.py): `test_a_write_back_reads_nothing_when_the_metadata_is_in_ram`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_first_write_reads_back_with_zeros_around_it`.

## Путь чтения

```mermaid
flowchart TD
    read(["Чтение чанка или некоторых его секторов"]) --> cached{"Секторы грязные в кэше?"}
    cached -- да --> copy["Скопировать их из элемента"]
    cached -- нет --> bit{"Бит чанка установлен?"}
    bit -- нет --> zeros["Нули, без чтения нижнего устройства"]
    bit -- да --> register["Встать в дерево чтений, скопировать обе записи из RAM"]
    register --> lower["Прочитать данные с нижнего устройства"]
    lower --> error{"Ошибка снизу?"}
    error -- да --> rebuild["Передать чтение воркеру на восстановление"]
    error -- нет --> crc{"Каждый сектор совпадает с ведущим или замыкающим CRC?"}
    crc -- да --> only{"Сектор совпал только с ведущей копией, чанк не записан обратно после flush?"}
    only -- да --> settle["Передать чанк воркеру на согласование"]
    only -- нет --> ok(["Завершить"])
    settle --> ok
    crc -- нет --> rebuild
    rebuild --> ok
    copy --> ok
    zeros --> ok
```

Покрыто [`test_cache.py`](../../tests/test_cache.py): `test_a_read_of_a_partly_dirty_chunk`,
`test_a_dirty_sector_reads_while_a_clean_one_is_damaged`, `test_a_read_of_a_clean_sector_waits_for_the_write_back`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_device_of_random_data_reads_zeros_once_formatted`;
[`test_corruption.py`](../../tests/test_corruption.py): `test_data_corruption_is_rebuilt_and_written_in_place`,
`test_crc_corruption_in_one_copy_is_covered_by_the_other`;
[`test_metadata.py`](../../tests/test_metadata.py): `test_a_read_takes_one_lower_read_when_the_metadata_is_in_ram`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_failed_data_sector_is_rebuilt_and_written_in_place`;
[`test_lost_writes.py`](../../tests/test_lost_writes.py): `test_old_data_put_back_is_found_once_the_new_was_read`;
[`test_crash.py`](../../tests/test_crash.py): `test_a_second_crash_after_one_between_the_copies`. Восстановление:
[Восстановление при чтении](#восстановление-при-чтении).

## Восстановление при чтении

Что происходит с чтением A, чьё нижнее чтение отказало или чей сектор не прошёл CRC? У такого чтения есть стирание, и
воркер восстанавливает его по другим членам S и её чётности (D42).

```mermaid
flowchart TD
    erasure(["Чтение A со стиранием"]) --> entry{"У A есть элемент в кэше?"}
    entry -- "да, его обратная запись отказала" --> eio["EIO для этих секторов, растёт rebuild_failed"]
    entry -- да --> later["Оставлено до прохода после его обратной записи"] --> entry
    entry -- нет --> ready["Дождаться, пока в S ничего не будет в полёте, записать обратно её грязные элементы чётности"]
    ready --> deferred{"A отложен?"}
    deferred -- да --> fromnew["Решить A по чётности новых данных"] --> take
    deferred -- нет --> solve["Заново прочитать остальные; стирания и отложенные члены — неизвестные"]
    solve --> enough{"На каждом смещении неизвестных не больше, чем осталось чётностей?"}
    enough -- нет --> eio
    enough -- да --> take{"CRC A принимает значение?"}
    take -- да --> give(["Чтение его получает, оно пишется на место, растёт rebuilt"])
    take -- нет --> again{"Есть другой выбор чётностей или, в помеченной полосе, другая попытка?"}
    again -- да --> solve
    again -- нет --> eio
```

CRC A принимает значение, если его принимает одна из его копий; в полосе, помеченной к пересчёту, чья чётность может
отставать от данных, — только если обе или, для сектора, записанного обратно после последней синхронизации, ведущая.
Попытки помеченной полосы с членами, которые очистил discard, нарисованы в [Попытки с отброшенными
членами](#попытки-с-отброшенными-членами). Пересчёт полосы или догон восстанавливает член, который читает, так же, до
вычисления чётности; член, который восстановить нельзя, оставляет полосу застрявшей, вместо ошибки. Правила:
[Восстановление ждёт чётности](PROTOCOL.md#восстановление-ждёт-чётности), [Значение — только если его принимает
CRC](PROTOCOL.md#значение--только-если-его-принимает-crc), [Отложенные члены
неизвестны](PROTOCOL.md#отложенные-члены-неизвестны). Покрыто [`test_rebuild.py`](../../tests/test_rebuild.py)
(целиком); [`test_corruption.py`](../../tests/test_corruption.py):
`test_data_corruption_is_rebuilt_and_written_in_place`,
`test_data_corruption_beyond_the_parity_fails_only_that_sector`, `test_crc_corruption_fails_only_that_sector`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_a_failed_data_sector_is_rebuilt_and_written_in_place`,
`test_a_failed_write_in_place_leaves_the_sector_to_rebuild_again`; [`test_cache.py`](../../tests/test_cache.py):
`test_a_dirty_sector_reads_while_a_clean_one_is_damaged`. В драйвере: `src/rebuild.c`: `cache_rebuild_ready`,
`cache_rebuild_chunk`, `cache_rebuild_take`.

## Попытки с отброшенными членами

В полосе, помеченной к пересчёту, чётность на устройстве может ещё кодировать данные члена, который с тех пор очистил
discard (D44), здесь это B. Как восстанавливается A, когда первая попытка, с B как нулями, не даёт ничего, что
принимает его CRC?

```mermaid
flowchart TD
    one["Попытка 1: B как нули"] -- отвергнуто --> two["Попытка 2: B тоже неизвестен, если чётностей хватает"]
    two -- отвергнуто --> three["Попытка 3: B по своей записи метаданных, его данные внизу читаются"]
    three -- отвергнуто --> four["Попытка 4: B тоже неизвестен там, где у него надгробие"]
    four -- отвергнуто --> eio["EIO"]
    one -- принято --> give(["A восстановлен"])
    two -- принято --> give
    three -- принято --> give
    four -- принято --> give
```

В попытке 3 B берётся по копиям своего CRC:

| Копии CRC члена B | B в попытке 3 |
| --- | --- |
| Нули в обеих | Нули |
| Одна из копий принимает его данные внизу | Известен: его данные внизу |
| Надгробие | Известен без проверки: его данные внизу |
| Ни одна не принимает, как когда он внизу повреждён, не читается или потерял метаданные | Неизвестен |

Попытка принимается, только если CRC A принимает значение, которое она даёт, так что неверная попытка безопасна.
Попытка 1 — та же, что у любой полосы. B читается тихо: его данные никому больше не нужны, поэтому его ошибки не
считаются. Правила: [Отброшенные члены пробуются](PROTOCOL.md#отброшенные-члены-пробуются), [Надгробие, пока не
последует чётность](PROTOCOL.md#надгробие-пока-не-последует-чётность). Покрыто
[`test_rebuild.py`](../../tests/test_rebuild.py):
`test_a_member_is_rebuilt_with_the_discarded_ones_its_parity_still_encodes`,
`test_a_discarded_member_is_read_quietly`, `test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes`,
`test_a_member_is_rebuilt_once_a_deferred_one_of_its_stripe_is_discarded`. В драйвере: `src/rebuild.c`:
`cache_rebuild_chunk`, `cache_rebuild_cleared`.

## Элемент кэша

```mermaid
stateDiagram-v2
    [*] --> FREE
    FREE --> DIRTY: запись сверху
    DIRTY --> DIRTY: ещё одна запись
    DIRTY --> WRITING: выбран воркером
    WRITING --> FREE: все задания удались
    WRITING --> FAILED: задание не удалось
    FAILED --> DIRTY: flush, suspend или запись в него
    DIRTY --> FREE: discard чанка
    FAILED --> FREE: discard чанка
    note right of WRITING
        записи в него и чтения его
        чистых секторов ждут в dcorr_map
    end note
    note right of FAILED
        каждый flush отказывает, пока такой есть
        когда неудачны все элементы, записи отказывают
    end note
```

Покрыто [`test_cache.py`](../../tests/test_cache.py): `test_a_suspend_writes_back`,
`test_a_read_of_a_clean_sector_waits_for_the_write_back`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_failed_write_is_reported`,
`test_writes_fail_while_reads_go_on`, `test_a_cache_full_of_failed_chunks_refuses_writes`;
[`test_discard.py`](../../tests/test_discard.py): `test_data_in_the_cache_is_dropped_by_a_discard`.

## Проход воркера

В каком порядке воркер делает то, что его ждёт, и что оставляет следующему проходу? Один проход, от пробуждения до
момента, когда он назначает себе следующий.

```mermaid
flowchart TD
    wake(["Разбужен: возрастом, давлением, flush, discard, согласованием, восстановлением, suspend"]) --> disc["Discard, когда обратных записей в полёте нет"]
    disc --> settle["Чанки, переданные чтениями: согласованы"]
    settle --> reb["Чтения со стиранием: восстановлены"]
    reb --> pick["Берёт flush, грязные элементы, которым пора, и элементы чётности, которым пора"]
    pick --> par["Пишет обратно элементы чётности"]
    par --> first["Догоняет полосы групп под охраной и полосы сверх пониженного D"]
    first --> data["Пишет обратно следующий элемент с его соседями, streets"]
    data --> half["Догоняет, пока занята половина пула чётности новых данных"]
    half -- "элементы остались" --> data
    half -- "не осталось" --> all{"Flush или suspend?"}
    all -- да --> par2["Ждёт данных, пишет обратно элементы чётности, ставшие от них грязными"]
    par2 --> res["Пересчитывает помеченные полосы"]
    all -- нет --> logged["После первого resume: пересчитывает полосы журнала"]
    res --> sync["Для flush: ждёт каждой обратной записи, синхронизирует, завершает его"]
    logged --> idle["Больше ничто не ждёт, или suspend: догоняет, самую старую полосу первой"]
    sync --> idle
    idle --> next(["Назначает себе следующий проход к возрасту следующего элемента"])
```

Пора тем элементам, что старше 1 секунды, и стольким, чтобы свободных хватало, а для flush или suspend — всем. Когда
синхронизация или запись журнала отказала, элементы, взятые, но ещё не отправленные, отказывают без ввода-вывода и
сохраняют данные, flush отказывают, и до следующего прохода ничего не догоняется. Чётность идёт первой, чтобы ни один
взятый элемент не ждал, пока пишутся данные. Покрыто [`test_cache.py`](../../tests/test_cache.py):
`test_dirty_data_is_written_back_by_age`, `test_a_write_reaches_the_lower_device_on_a_flush`,
`test_a_suspend_writes_back`, `test_writes_larger_than_the_cache_wait_for_free_entries`;
[`test_defer.py`](../../tests/test_defer.py) (целиком); [`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_a_chunk_whose_barrier_fails_is_not_written_back`. В драйвере: `src/writeback.c`: `cache_worker`,
`cache_settle_reads`; `src/cache.c`: `cache_discard_bios`; `src/sync.c`: `cache_complete_flushes`.

## Streets и задания

Какими нижними записями становятся соседние грязные чанки и когда одно задание ждёт другого? Слоты 62–65 одной
единицы чередования, все записаны раньше, 62–64 грязные целиком, у 65 грязные секторы 0–3 и 6–7. Слот 64 — первый в
блоке метаданных 1.

```mermaid
flowchart LR
    subgraph dirty["Грязные элементы"]
        e62["62: секторы 0–7"]
        e63["63: секторы 0–7"]
        e64["64: секторы 0–7"]
        e65a["65: секторы 0–3"]
        e65b["65: секторы 6–7"]
    end
    s1["Street 1: 28 секторов"]
    s2["Street 2: 2 сектора"]
    e62 --> s1
    e63 --> s1
    e64 --> s1
    e65a --> s1
    e65b --> s2
    s1 --> j1["Задание 1: блоки метаданных 0 и 1 с FUA, затем один bio данных"]
    s2 --> j2["Задание 2: блок метаданных 1 с FUA, затем один bio данных"]
```

Street заканчивается на чистом секторе, на конце единицы чередования для данных и региона для чётности и на пределе,
128 чанков или `max_sectors` нижнего устройства, где он обрезается назад до границы блока метаданных. Оба задания
пишут блок метаданных 1 из одной и той же памяти, поэтому задание 2 ждёт задания 1:

```mermaid
sequenceDiagram
    participant W as Воркер
    participant J1 as Задание 1
    participant J2 as Задание 2
    participant Low as Нижнее устройство
    W->>Low: биты полос в журнале, с FUA, где очищены
    W->>J1: отправлено
    W->>J2: отправлено, блок 1 занят: ждёт задания 1
    J1->>J1: CRC в ведущую копию в RAM
    J1->>Low: блоки метаданных 0 и 1 с FUA
    J1->>Low: затем данные, 28 секторов
    Note over J1: кончилось: 62–64 свободны, область закреплена
    J1->>J2: размещено снова, стартует
    J2->>J2: CRC в ведущую копию в RAM
    J2->>Low: блок метаданных 1 с FUA
    J2->>Low: затем данные, 2 сектора
    Note over J2: кончилось: 65 свободен, его последнее задание выполнено
```

Элемент свободен, когда удались все его задания; неудачное задание делает неудачным каждый элемент своего street.
Streets без общего блока метаданных идут одновременно, до 256 заданий. Покрыто
[`test_streets.py`](../../tests/test_streets.py) (целиком); [`test_cache.py`](../../tests/test_cache.py):
`test_the_write_backs_of_chunks_sharing_a_metadata_block_wait_for_its_metadata`. В драйвере: `src/writeback.c`:
`cache_gather`, `cache_next_street`, `cache_submit_job`, `cache_place_job`, `cache_job_submit`, `cache_job_end`.

## Область метаданных в RAM

Когда читаются метаданные региона и когда их можно выбросить? Одна из 32 областей, которая держит обе копии
метаданных одного региона.

```mermaid
stateDiagram-v2
    [*] --> Free
    Free --> Loading: региону нужна область
    Loading --> Held: обе копии прочитаны
    Held --> Unused: последний держатель отпускает её
    Unused --> Held: её регион снова нужен
    Held --> Pinned: закончилась обратная запись или discard
    Pinned --> Unused: синхронизация записала замыкающую копию
    Unused --> Loading: она нужна другому региону
    Unused --> Free: suspend
    Free: Свободна
    Loading: Загружается
    Held: Занята чтением или заданием
    Unused: Не используется, в LRU
    Pinned: Закреплена, её замыкающая копия отстаёт
    note right of Loading
        кому нужен регион,
        тот ждёт, и dcorr_map тоже
    end note
    note right of Pinned
        её занимают и чтения, и задания.
        Когда занято или закреплено 16 областей,
        сначала идёт вынужденный flush
    end note
```

Другой регион берёт область, которая не используется дольше всех. Область с блоком метаданных, не прочитавшимся в
обеих копиях, читает заново следующий, кому она понадобится, когда её отпустят. Воркер синхронизирует перед street,
когда занята половина областей, так что чтение всегда находит незакреплённую. Покрыто
[`test_metadata.py`](../../tests/test_metadata.py) (целиком);
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_device_works_again_once_the_sector_reads`. В
драйвере: `src/metadata.c`: `metadata_get`, `metadata_load`, `metadata_crowded`, `metadata_drop`;
`src/metadata_trail.c`: `metadata_written`, `metadata_write_trails`; `src/sync.c`: `cache_crowded_flush`.

## Кто кого ждёт

Может ли драйвер ждать того, что даст только сам ожидающий? Стрелка идёт от того, кто ждёт, к тому, кто ожидание
заканчивает; если по стрелкам нет пути назад, каждое ожидание кончается, когда отвечает нижнее устройство.

```mermaid
flowchart TD
    susp["Suspend"] -- "всё записано обратно" --> worker
    map["Bio в dcorr_map, до дерева чтений"] -- "свободный элемент, элемент под обратной записью" --> worker
    worker["Воркер"] -- "чтения чанка, который пишут обратно или отбрасывают" --> tree["Чтение в дереве чтений"]
    worker -- "задание, место в полёте, конец заданий" --> wq["io_wq: завершения чтений и заданий"]
    worker -- "область" --> load["Загрузки областей метаданных"]
    tree -- "место в полёте" --> wq
    tree -- "область" --> load
    wq -- "не ждут ничего, кроме bio" --> low["Нижнее устройство"]
    load -- "свои чтения" --> low
    worker -- "flush, журнал, битовые карты, чтения для чётности" --> low
```

Две вещи не дают стрелкам замкнуться. Чтение входит в дерево чтений, только когда ему больше ничего не нужно от кэша,
так что воркер никогда не ждёт чтения, которое ждёт его. А области, которые отпустила бы только синхронизация
воркера, никогда не кончаются: воркер синхронизирует, когда занята половина из них, прежде чем взять ещё одну; это
вопрос счёта, которого lockdep не видит. У пула чётности стрелки нет, так как воркер опустошает его сам, обратными
записями, которым новый элемент чётности не нужен. Покрыто [`test_memory.py`](../../tests/test_memory.py):
`test_reads_and_jobs_in_flight_stay_under_the_limit`; [`test_stress.py`](../../tests/test_stress.py) (целиком);
[`test_metadata.py`](../../tests/test_metadata.py):
`test_the_driver_flushes_by_itself_when_half_the_areas_are_pinned`; и всем набором на минимальных пулах с включёнными
псевдо-блокировками lockdep. В драйвере: `src/waits.h`: `dcorr_might_wait_completion`, `dcorr_might_wait_worker`;
`src/cache.c`: `cache_take_entry`; `src/parity.c`: `cache_stripes_ready`.

## Синхронизация

```mermaid
sequenceDiagram
    participant Up as Flush сверху
    participant W as Воркер
    participant Low as Нижнее устройство
    Up->>W: пустой flush или запись FUA
    W->>Low: записать обратно каждый грязный элемент, данных, затем чётности
    W->>Low: пересчитать полосы, оставшиеся помеченными
    W->>Low: flush
    Note over Low: записанные обратно данные и чётность долговечны
    W->>Low: первая копия каждого блока битовой карты с новыми битами
    opt блок записан
        W->>Low: flush
    end
    Note over Low: бит на устройстве означает долговечные данные
    W-->>Up: завершить, с ошибкой, если не удался элемент или блок
    W->>W: очистить в журнале полосы, которые ничего не ждут
    W->>Low: замыкающие метаданные, нули или надгробие для отброшенных чанков
    W->>Low: вторая копия битовой карты, первая копия журнала
    opt что-то записано
        W->>Low: flush
        W->>Low: вторая копия журнала с FUA
    end
    Note over Low: обе копии долговечны до следующей обратной записи
```

Покрыто [`test_durability.py`](../../tests/test_durability.py) (целиком);
[`test_metadata.py`](../../tests/test_metadata.py): `test_the_trailing_copy_is_written_after_a_flush`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_bit_reaches_the_device_only_with_a_flush`,
`test_a_flush_fails_when_the_first_copy_of_a_block_fails_to_write`, `test_a_second_copy_that_fails_to_write_is_counted`;
[`test_crash.py`](../../tests/test_crash.py): `test_flushed_writes_survive_a_crash`.

Та же синхронизация выполняется для барьера, когда занята половина областей метаданных, и при suspend. Если первый
flush не удался, flush сверху отказывают и замыкающая копия не пишется; чанки, записанные обратно, остаются
закреплёнными до следующей синхронизации: [Неудавшийся flush нижнего устройства](#неудавшийся-flush-нижнего-устройства).

## Жизнь полосы

Что происходит с полосой между двумя записями сверху и что возвращает ей чётность, совпадающую с данными? Полоса S из
2 + 1, её члены данных A и B и её чётность P, как в [правилах](PROTOCOL.md).

```mermaid
stateDiagram-v2
    [*] --> Matches
    Matches --> Dirty: запись сверху в A
    Dirty --> Delta: read-modify-write члена A
    Delta --> ParityDirty: запись A удалась
    ParityDirty --> Matches: P записана обратно, затем синхронизация
    Dirty --> Deferred: A отложен, D больше 0
    Deferred --> Matches: догон, затем синхронизация
    Delta --> Marked: запись отказала, старые данные не прошли CRC
    ParityDirty --> Marked: P не записалась или не прошла CRC
    Marked --> Matches: пересчитана операцией над полосой
    Marked --> Stuck: отказало больше членов, чем покрывает P
    Stuck --> Marked: записан член
    Matches: P совпадает с A и B, ничего не ждёт
    Dirty: A грязный в кэше
    Delta: дельта A ожидает в элементе P
    ParityDirty: элемент P грязный
    Deferred: A на устройстве, его изменение в чётности новых данных
    Marked: Помечена к пересчёту
    Stuck: Застряла, её бит остаётся
```

Каким путём идёт обратная запись, нарисовано [ниже](#каким-путём-идёт-обратная-запись); read-modify-write — в
[Read-modify-write и элемент чётности](#read-modify-write-и-элемент-чётности); бит S в журнале, который каждое
состояние, кроме первого, держит установленным, — в [Журнал грязных полос](#журнал-грязных-полос). Правила: [Только
проверенные старые данные](PROTOCOL.md#только-проверенные-старые-данные), [Дельта после
записи](PROTOCOL.md#дельта-после-записи), [Старая чётность проверена](PROTOCOL.md#старая-чётность-проверена),
[Пересчитана, никогда не починена дельтой](PROTOCOL.md#пересчитана-никогда-не-починена-дельтой). Покрыто
[`test_parity.py`](../../tests/test_parity.py) (целиком) и [`test_defer.py`](../../tests/test_defer.py) (целиком).

## Каким путём идёт обратная запись

Каким путём воркер пишет обратно член полосы? Выбор делается для каждой полосы пачки, и в пачке только полосы,
которые идут одним путём.

```mermaid
flowchart TD
    start(["Член S к обратной записи"]) --> marked{"S помечена к пересчёту?"}
    marked -- да --> stuck{"Застряла?"}
    stuck -- да --> plain["Одни данные, без чётности"]
    stuck -- нет --> op["Операция над полосой: S пересчитана"]
    marked -- нет --> pool{"D больше 0?"}
    pool -- нет --> rmw["Read-modify-write"]
    pool -- да --> may{"Можно отложить ещё один член S?"}
    may -- нет --> has{"У S есть отложенные члены?"}
    has -- да --> catch["Операция над полосой: догон"]
    has -- нет --> rmw
    may -- да --> room{"У S есть элемент чётности новых данных или есть свободный?"}
    room -- да --> defer["Отложена: одни данные, их изменение в чётности новых данных"]
    room -- нет --> rmw
```

Можно отложить ещё один член S, пока её отложенных членов вместе с этим не больше D, её группа не под охраной и ни
один элемент чётности S ничего не держит, так что в полёте у неё только отложенные обратные записи. Правила:
[Элементы чётности из собственного пула](PROTOCOL.md#элементы-чётности-из-собственного-пула), [Пересчитана, никогда
не починена дельтой](PROTOCOL.md#пересчитана-никогда-не-починена-дельтой). Покрыто
[`test_parity.py`](../../tests/test_parity.py):
`test_a_rewrite_over_old_data_that_fails_its_crc_recomputes_the_stripe`,
`test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written`;
[`test_defer.py`](../../tests/test_defer.py) (целиком); [`test_cost.py`](../../tests/test_cost.py):
`test_a_deferred_member_costs_its_data_then_a_catch_up_of_the_other_members`. В драйвере: `src/parity.c`:
`cache_stripe_kind`, `cache_write_back_stripes`.

## Read-modify-write и элемент чётности

В каком порядке read-modify-write члена A обновляет P и что делает отказ?

```mermaid
sequenceDiagram
    participant W as Воркер
    participant E as Элемент P
    participant Low as Нижнее устройство
    W->>E: взят из пула чётности
    W->>Low: прочитать старый A, проверить его CRC
    Note over W: нули, без чтения, если бит A очищен
    W->>E: дельта A ожидает
    W->>Low: записать A
    Low-->>W: записано
    W->>E: дельта добавлена, элемент грязный
    Note over W,Low: позже, по возрасту, при flush или нехватке пула
    W->>Low: прочитать старую P, проверить её CRC
    W->>Low: записать P плюс дельты
    Note over W,Low: отказ в любом месте помечает S, дельты выброшены
```

Дельты записей, пришедших, пока P пишется обратно, собираются в её элементе для следующей, так что много записей
членов стоят одной записи P. Правила: [Элементы чётности из собственного
пула](PROTOCOL.md#элементы-чётности-из-собственного-пула), [Только проверенные старые
данные](PROTOCOL.md#только-проверенные-старые-данные), [Дельта после записи](PROTOCOL.md#дельта-после-записи),
[Старая чётность проверена](PROTOCOL.md#старая-чётность-проверена), [Пересчитана, никогда не починена
дельтой](PROTOCOL.md#пересчитана-никогда-не-починена-дельтой). Покрыто [`test_parity.py`](../../tests/test_parity.py)
(целиком); [`test_cost.py`](../../tests/test_cost.py): `test_a_rewrite_reads_its_old_data_and_the_old_parity_only`,
`test_the_deltas_of_many_writes_go_into_one_write_of_each_parity`. В драйвере: `src/parity.c`:
`cache_write_back_rmw`, `cache_parity_settle`, `cache_write_back_parity`, `cache_finish_parity`.

## Операция над полосой

Как операция над полосой вычисляет всю чётность S и что, если член отказал? Одна и та же операция — это и пересчёт
помеченной полосы, и догон отложенной чётности, и она берёт с собой члены S, которым пора быть записанными обратно.

```mermaid
sequenceDiagram
    participant W as Воркер
    participant E as Элемент P
    participant Low as Нижнее устройство
    Note over W: ждёт, пока в S ничего не будет в полёте
    W->>E: взят из пула чётности
    W->>Low: прочитать B, проверить его CRC
    Note over W: A из кэша, отложенный член — из чётности новых данных
    alt B отказал, пересчёт или догон
        W->>Low: B восстановлен по P, записан на место
    else B восстановить нельзя
        Note over W: S застряла, её данные пишутся обратно одни
    end
    W->>E: P вычислена целиком
    W->>Low: записать A
    W->>Low: записать P
    Note over W: S больше не помечена, чётность новых данных возвращена
```

Read-modify-write члена S ждёт операции над полосой, а операция над полосой — каждой обратной записи S, так что
никакая дельта не ложится на чётность, вычисленную целиком. Правила: [Одна на своей
полосе](PROTOCOL.md#одна-на-своей-полосе), [Только проверенные члены](PROTOCOL.md#только-проверенные-члены), [Полоса,
которую нельзя пересчитать](PROTOCOL.md#полоса-которую-нельзя-пересчитать). Покрыто
[`test_parity.py`](../../tests/test_parity.py):
`test_a_stripe_operation_takes_no_neighbour_that_goes_by_read_modify_write`,
`test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written`;
[`test_rebuild.py`](../../tests/test_rebuild.py):
`test_a_catch_up_rebuilds_a_member_not_deferred_and_writes_it_in_place`,
`test_a_resync_rebuilds_a_member_only_where_both_copies_of_the_crc_accept`. В драйвере: `src/parity.c`:
`cache_stripes_ready`, `cache_stripe_compute`, `cache_write_back_op`, `cache_write_back_plain`.

## Отложенная чётность и догон

Что оставляет за собой отложенная запись A и как S догоняется? S из 2 + 1 при D = 1.

```mermaid
sequenceDiagram
    participant W as Воркер
    participant N as Чётность новых данных
    participant Low as Нижнее устройство
    W->>Low: бит S установлен, журнал с FUA
    W->>N: изменение A
    W->>Low: записать один A, без чтений
    Note over Low: P ещё кодирует старый A: у B остаётся m - D
    opt A записан снова
        W->>Low: прочитать A, проверить его CRC
        W->>N: старое значение A вычесть, новое прибавить
        W->>Low: записать A
    end
    Note over W: простой, пул наполовину полон или suspend
    W->>Low: догон: прочитать B
    W->>N: A берётся отсюда, не читается
    W->>Low: записать P
    W->>N: возвращена
```

Догон идёт с самой старой полосы, вместе с соседями, у которых тоже есть отложенные члены; сразу — для полос группы,
попавшей под охрану, где ошибка сделала D нулём, и для полос сверх пониженного D. Обратная запись, которая вывела бы
S за D, идёт догоном. Правила: [Не больше D отложенных членов](PROTOCOL.md#не-больше-d-отложенных-членов), [Догон из
чётности новых данных](PROTOCOL.md#догон-из-чётности-новых-данных), [Отложенный член прочитан, прежде чем записан
снова](PROTOCOL.md#отложенный-член-прочитан-прежде-чем-записан-снова), [Каждая отложенная полоса
догнана](PROTOCOL.md#каждая-отложенная-полоса-догнана). Покрыто [`test_defer.py`](../../tests/test_defer.py)
(целиком); [`test_cost.py`](../../tests/test_cost.py):
`test_a_deferred_member_costs_its_data_then_a_catch_up_of_the_other_members`,
`test_a_write_in_a_row_with_d_equal_to_m_catches_up_once_for_every_d_plus_1_members`. В драйвере: `src/parity.c`:
`cache_stripe_kind`, `cache_write_back_defer`, `cache_catch_up`, `cache_catch_up_first`.

## Журнал грязных полос

Когда бит полосы в журнале ставится и очищается и что находит крах? Полоса S из 2 + 1, её члены данных A и B и её
чётность P, как в [правилах](PROTOCOL.md).

```mermaid
stateDiagram-v2
    [*] --> Clear
    Clear --> SetInRam: пора обратной записи в S
    SetInRam --> Set: блок журнала записан с FUA
    Set --> Set: обратные записи A, B и P
    Set --> Clear: синхронизация, S ничего не ждёт
    Set --> Marked: крах, затем первый resume
    Set --> Marked: обратная запись отказала
    Clear --> Clear: крах: P совпадает с A и B
    SetInRam --> Clear: крах: из S ничего не записано
    Marked --> Set: S пересчитана
    Marked --> Stuck: член отказал, сверх чётности
    Stuck --> Marked: записан член
    Clear: Очищен, и на устройстве тоже
    SetInRam: Установлен только в RAM
    Set: Установлен на устройстве
    Marked: Помечена к пересчёту
    Stuck: Застряла, её бит остаётся
```

Правила: [Бит до записи](PROTOCOL.md#бит-до-записи), [Очистка после чётности](PROTOCOL.md#очистка-после-чётности),
[Пересчёт при первом resume](PROTOCOL.md#пересчёт-при-первом-resume). Покрыто
[`test_log.py`](../../tests/test_log.py) (целиком) и [`test_crash.py`](../../tests/test_crash.py):
`test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`,
`test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`. В драйвере: `src/stripe_log.c`: `stripe_log_set`,
`stripe_log_clear`; `src/parity.c`: `cache_clear_log`, `cache_resync_logged`.

## Неудавшийся flush нижнего устройства

```mermaid
sequenceDiagram
    participant W as Воркер
    participant M as Метаданные в RAM
    participant Low as Нижнее устройство
    W->>Low: обратная запись чанка A, версия 2: ведущая копия с FUA, затем данные
    W->>M: A записан после flush, его область закреплена
    W->>Low: flush
    Low-->>W: отказ
    Note over M: область остаётся закреплённой, A всё ещё считается записанным после flush
    W->>W: следующая обратная запись A, версия 3: сначала барьер
    W->>Low: flush
    alt flush снова отказывает
        Low-->>W: отказ
        W->>W: обратная запись отменяется, A хранит версию 3 в RAM, flush отказывают
    else flush удаётся
        Low-->>W: готово, версия 2 долговечна
        W->>Low: замыкающая копия A получает версию 2, затем ведущая версию 3 и данные
    end
```

Покрыто [`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_a_chunk_written_back_again_after_a_failed_flush_takes_a_barrier`, барьер с неудавшимся flush между двумя
обратными записями, как и без него, и `test_a_chunk_whose_barrier_fails_is_not_written_back`.

## Крах между двумя копиями

Что хранит сектор после краха в каждой точке обратной записи новых данных поверх старых и что читается.

```mermaid
stateDiagram-v2
    direction LR
    steady: данные старые, ведущая старая, замыкающая старая
    leadnew: данные старые, ведущая НОВАЯ, замыкающая старая
    datanew: данные НОВЫЕ, ведущая НОВАЯ, замыкающая старая
    settled: данные НОВЫЕ, ведущая НОВАЯ, замыкающая НОВАЯ
    [*] --> steady
    steady --> leadnew: ведущий блок метаданных с FUA
    leadnew --> datanew: данные записаны, flush
    datanew --> settled: замыкающая копия после flush
    note right of leadnew: старые данные совпадают с замыкающей копией, читаются старые
    note right of datanew: новые данные совпадают с ведущей копией, читаются новые
```

Крах в любом состоянии оставляет каждый сектор читаемым, старым или новым. Крах в средних состояниях вместе с
потерянным сектором той копии, которая совпадает, делает чанк неудачным, пока сектор не читается, по решению, а
запись соседа не делает это постоянным: [Блок метаданных, восстановленный из одной
копии](#блок-метаданных-восстановленный-из-одной-копии). Крах после
flush сверху и до замыкающей копии оставляет состояние с новыми данными; первое его чтение, совпадающее только с
ведущей копией, передаёт чанк воркеру на согласование, см. [Путь чтения](#путь-чтения).

Покрыто [`test_crash.py`](../../tests/test_crash.py): `test_a_write_cut_between_data_and_metadata_reads_old_or_new`,
`test_chunks_of_a_region_cut_between_flushes_read_old_or_new_each`, `test_ext4_survives_a_crash_after_each_fsync`,
`test_ext4_survives_a_crash_at_any_flush`.

## Перед обратной записью: барьер и согласование

```mermaid
flowchart TD
    start(["Street собран для обратной записи"]) --> since{"Его чанк записывался обратно после последнего flush?"}
    since -- да --> barrier["Барьер, один раз на street: ждать заданий, синхронизировать"]
    since -- нет --> clear{"Бит одного из них очищен, пока очистка discard ещё не синхронизирована?"}
    clear -- да --> barrier
    clear -- нет --> unwritten
    barrier --> unwritten{"Для каждого чанка: его бит очищен?"}
    unwritten -- "да, и очистки синхронизированы" --> whole["Первая обратная запись: весь чанк, нули вокруг данных, без согласования"]
    unwritten -- нет --> differ{"Копии различаются в секторах для записи?"}
    unwritten -- "да, но синхронизация не удалась: согласуется как записанный" --> differ
    differ -- нет --> jobs(["Отправить задание street"])
    differ -- да --> settle["Согласование: прочитать чанк"]
    settle --> match{"Каждый такой сектор совпадает"}
    match -- "с ведущей копией" --> fua["Записать этот CRC в замыкающую копию с FUA"]
    match -- "с замыкающей копией" --> jobs
    match -- "ни с одной" --> count["Учесть несовпадение, оставить его видимым"]
    fua --> jobs
    count --> jobs
    whole --> jobs
```

Покрыто [`test_crash.py`](../../tests/test_crash.py):
`test_a_chunk_written_back_twice_between_flushes_reads_one_of_its_versions`,
`test_a_second_crash_after_one_between_the_copies`, `test_first_writes_cut_anywhere_read_zeros_or_new`,
`test_a_write_after_a_discard_cut_anywhere_reads_zeros_or_new`;
[`test_corruption.py`](../../tests/test_corruption.py):
`test_a_sector_whose_copies_differ_is_read_before_it_is_written`, `test_only_the_sectors_written_are_read_first`,
`test_a_sector_matching_neither_copy_is_counted_before_it_is_written`;
[`test_discard.py`](../../tests/test_discard.py): `test_a_write_after_a_discard_is_written_whole_after_a_barrier`,
`test_a_second_write_after_a_flushed_discard_needs_no_barrier`.

## Битовая карта: выбор копии блока

```mermaid
flowchart TD
    start(["Первый resume: прочитаны обе копии блока"]) --> lv{"Ведущая копия годна? CRC от соли, группа, индекс, роль"}
    lv -- да --> both{"Замыкающая тоже годна?"}
    lv -- нет --> tv{"Замыкающая годна?"}
    both -- да --> newer["Взять ту, у которой больше поколение; более старая переписывается следующим flush"]
    both -- нет --> single["Взять ведущую, починить другую следующим flush"]
    tv -- да --> single2["Взять замыкающую, починить другую следующим flush"]
    tv -- нет --> ro["Диапазон только для чтения: чанки читаются как записанные, решает CRC, записи и discard отказывают"]
```

Покрыто [`test_bitmap.py`](../../tests/test_bitmap.py): `test_one_damaged_copy_is_covered_and_repaired`,
`test_the_copy_with_the_larger_generation_is_taken`, `test_a_block_of_another_place_or_device_is_not_taken`,
`test_a_block_invalid_in_both_copies_makes_its_range_read_only`,
`test_a_discard_touching_a_read_only_block_fails_whole`, `test_a_reload_keeps_the_bits_the_old_table_sets`;
[`test_lost_writes.py`](../../tests/test_lost_writes.py):
`test_a_lost_copy_of_a_block_of_the_bitmap_is_covered_by_the_other`, а для переписанной более старой копии
`test_an_older_copy_is_rewritten_before_the_newer_is_lost`. Чанк, раньше отброшенный или обнулённый, в диапазоне
только для чтения не проходит проверку CRC, см. [Discard и его ловушка](#discard-и-его-ловушка).

## Discard и его ловушка

```mermaid
sequenceDiagram
    participant Up as Верхний уровень
    participant Map as dcorr_map
    participant W as Воркер
    participant Low as Нижнее устройство
    Up->>Map: discard
    alt ни одного целого чанка
        Map-->>Up: сразу завершить
    else затрагивает диапазон только для чтения
        Map-->>Up: ошибка
    else
        Map->>W: поставить в очередь
        W->>W: ждать обратных записей в полёте
        W->>Low: полосы записанных чанков установлены в журнале, FUA, с ожиданием
        alt журнал не записался
            W-->>Up: ошибка, с этого места ничего не сброшено и не очищено
        else
            W->>W: за один захват блокировки - сбросить элементы его целых чанков, очистить их биты, учесть очистку, пометить их полосы к пересчёту
            W->>W: пометить чанки, чей бит был установлен, в области их региона, закреплённой
            W-->>Up: завершить - внизу записан только журнал
        end
    end
    Note over Low: на устройстве бит всё ещё установлен до следующей синхронизации
    Up->>Map: flush
    W->>Low: синхронизация - flush, первые копии битовой карты, flush
    W->>Low: нули в записи помеченных чанков или надгробие, пока чётность их полосы ещё может их кодировать
    Note over Low: с записями не совпадают никакие данные: в диапазоне только для чтения чанк не проходит свой CRC
    W->>Low: более поздняя синхронизация, когда полоса пересчитана - нули вместо надгробия
    Up->>Map: запись в чанк после discard
    W->>W: первая обратная запись, пока очистка не синхронизирована
    W->>Low: барьер - синхронизация, очищенный бит попадает на устройство
    W->>Low: весь чанк, ведущая копия с FUA, затем данные
    Note over Low: крах теперь читает нули, но никогда не чанк, не совпадающий ни с одной копией
```

Покрыто [`test_discard.py`](../../tests/test_discard.py) (целиком); [`test_crash.py`](../../tests/test_crash.py):
`test_a_discard_cut_anywhere_reads_old_or_zeros`, `test_a_write_after_a_discard_cut_anywhere_reads_zeros_or_new`,
`test_a_stripe_with_a_member_discarded_is_dirty_until_its_parity_follows`; [`test_log.py`](../../tests/test_log.py):
`test_a_discard_logs_the_stripes_of_the_members_written_alone`,
`test_a_discard_whose_write_of_the_log_fails_clears_nothing_more`; [`test_bitmap.py`](../../tests/test_bitmap.py):
`test_a_discard_touching_a_read_only_block_fails_whole`,
`test_a_zeroed_chunk_in_a_read_only_block_never_reads_its_old_data`;
[`test_rebuild.py`](../../tests/test_rebuild.py):
`test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes`,
`test_the_tombstones_go_once_the_stripe_has_no_data_left`. Правила: [Discard помечает свою полосу, после
журнала](PROTOCOL.md#discard-помечает-свою-полосу-после-журнала), [Надгробие, пока не последует
чётность](PROTOCOL.md#надгробие-пока-не-последует-чётность). В драйвере: `src/cache.c`: `cache_discard_part`;
`src/parity.c`: `cache_tomb`, `cache_zero_tombs`.

## Write zeroes

```mermaid
flowchart TD
    wz(["Write zeroes с сектора 3 чанка 4 по сектор 5 чанка 7"]) --> offered{"Есть ли у нижнего устройства write zeroes?"}
    offered -- нет --> writes["не предлагается: ядро пишет нулевые страницы, обычными записями через кэш"]
    offered -- да --> ro{"Затрагивает диапазон только для чтения?"}
    ro -- да --> fail["отклонено"]
    ro -- нет --> ends["неполные чанки 4 и 7: нули пишутся в их элементы, как запись"]
    ends --> whole["целые чанки 5 и 6: к воркеру как discard, полосы установлены в журнале, элементы сброшены, биты очищены"]
    whole --> done["завершено; нули читаются из кэша и без чтения снизу"]
    done --> durable["долговечно после следующего flush, как запись"]
```

Покрыто [`test_discard.py`](../../tests/test_discard.py):
`test_the_device_offers_discard_in_chunks_and_write_zeroes`,
`test_write_zeroes_reads_zeros_and_keeps_the_neighbours`, `test_write_zeroes_survives_recreating_the_device`,
`test_write_zeroes_over_data_in_the_cache`, `test_blkdiscard_z_zeroes_through_write_zeroes`,
`test_write_zeroes_inside_one_chunk_zeroes_only_its_sectors`,
`test_a_read_during_a_discard_never_returns_data_older_than_the_last_write`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_write_zeroes_is_not_offered_over_a_lower_device_without_it`.

## Сбои нижнего устройства

```mermaid
flowchart LR
    subgraph reads["Чтение не удаётся"]
        rd["сектор данных"] --> rdo["восстанавливается по своей полосе и пишется на место; иначе отказывают только bio над ним"]
        rm1["блок метаданных, одна копия"] --> rm1o["берётся из другой копии, с предупреждением; проверяется, прежде чем её перезаписать"]
        rm2["блок метаданных, обе копии"] --> rm2o["отказывают его 64 чанка, чтения и записи"]
    end
    subgraph writes["Запись не удаётся"]
        wd["обратная запись"] --> wdo["элемент FAILED, данные сохранены, flush отказывают, повтор"]
        wf["каждая обратная запись"] --> wfo["кэш заполняется неудачными элементами, новые записи отклоняются, чтения продолжаются"]
        wt["замыкающие метаданные"] --> wto["учитывается, ведущая копия продолжает работу"]
        wb["первая копия блока битовой карты"] --> wbo["flush отказывает, блок остаётся грязным"]
    end
    subgraph parity["Чётность и журнал"]
        wp["обратная запись чётности; старые данные или старая чётность не прочитались или не прошли CRC"] --> wpo["полоса помечена, её дельты выброшены, пересчитывается"]
        wl["первая копия блока журнала"] --> wlo["его обратные записи остаются в RAM, flush отказывают"]
        any["любая ошибка группы"] --> anyo["группа под охраной: D = 0 в ней"]
    end
```

Покрыто [`test_lower_errors.py`](../../tests/test_lower_errors.py) (целиком);
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_flush_fails_when_the_first_copy_of_a_block_fails_to_write`,
`test_a_second_copy_that_fails_to_write_is_counted`; [`test_parity.py`](../../tests/test_parity.py):
`test_a_failed_write_of_parity_has_its_stripe_recomputed_at_a_flush`, `test_a_failed_write_of_data_drops_its_delta`;
[`test_log.py`](../../tests/test_log.py): `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram`;
[`test_defer.py`](../../tests/test_defer.py): `test_an_error_puts_its_group_under_guard_until_the_table_is_replaced`.
Блок метаданных, не прочитавшийся в одной копии после краха: [Блок метаданных, восстановленный из одной
копии](#блок-метаданных-восстановленный-из-одной-копии); неудавшийся flush: [Неудавшийся flush нижнего
устройства](#неудавшийся-flush-нижнего-устройства).

## Блок метаданных, восстановленный из одной копии

```mermaid
flowchart TD
    load["Копия блока метаданных не читается: заполнена в RAM из другой, помечена как заполненная"] --> due["Пора писать блок из RAM: ведущий — обратной записью, замыкающий — синхронизацией или согласованием"]
    due --> again{"Неудавшаяся копия снова читается?"}
    again -- да --> take["Берётся в RAM, блок пишется как обычно"]
    again -- нет --> check["Каждый чанк блока читается и сравнивается с читающейся копией"]
    check --> match{"Все совпадают? Кроме покрытого записью, записанных после flush, никогда не записанных"}
    match -- да --> wr["Блок пишется из RAM"]
    match -- нет --> which{"Какая копия?"}
    which -- ведущая --> fail["Обратная запись отказывает, элемент сохраняется; соседи ждут, пока блок не прочитается или чанк не перезапишут целиком"]
    which -- замыкающая --> skip["Замыкающий блок оставляется, учитывается в trail_errors"]
```

После краха в обратной записи копии чанка различаются, и его данные совпадают только с одной; если эта копия не
читается, запись блока из RAM положила бы на устройство другой CRC, и чанк отказывал бы навсегда. Покрыто
[`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_a_block_rebuilt_from_one_copy_keeps_its_neighbours_readable`: при неудавшейся ведущей копии после краха после
данных обратная запись соседа отказывает, пока блок не вылечится; при неудавшейся замыкающей копии после краха до
данных сосед записывается, а замыкающий блок оставляется; при равных копиях и при снова читающейся неудавшейся
копии сосед записывается.

## Каждая ошибка — сигнал

```mermaid
flowchart LR
    err(["Ошибка: неудачное чтение, обратная запись или flush, несовпадение CRC, метаданные или битовая карта"]) --> cnt["растёт её счётчик в dmsetup status"]
    err --> log["строка в журнале ядра: имя из dmsetup, логический сектор; с ограничением частоты для каждого места кода каждого устройства"]
    err --> first{"Первая с момента создания таблицы?"}
    first -- да --> ev["рабочий элемент поднимает событие device mapper"]
    ev --> wait["dmsetup wait, dmeventd: пользователь читает счётчики и переносит данные"]
    first -- нет --> none["события нет"]
```

Покрыто [`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_the_first_error_raises_one_device_mapper_event`, `test_a_failed_read_is_counted_and_logged_with_the_device`,
`test_a_failed_metadata_read_is_counted_in_blocks`, `test_a_failed_flush_is_counted`,
`test_failed_write_is_reported`; [`test_corruption.py`](../../tests/test_corruption.py):
`test_every_damaged_sector_of_a_read_is_counted_and_logged`,
`test_a_flood_of_mismatches_is_counted_whole_and_logged_rate_limited`,
`test_a_flood_on_one_device_does_not_hide_the_errors_of_another`.

## Потерянные записи

Запись, подтверждённая нижним устройством, но так и не попавшая на его носитель.

```mermaid
flowchart TD
    lost(["Обратная запись, частично потерянная"]) --> what{"Что потеряно?"}
    what -- "данные перезаписи" --> a1["До flush: читаются старые данные, с ними совпадает замыкающая копия"]
    a1 --> a2["После flush: обе копии хранят новый CRC, старые данные его не проходят, новые восстанавливаются по чётности"]
    what -- "данные первой записи" --> b1["Восстанавливаются сразу: нули внизу не совпадают ни с одной копией, благодаря затравке"]
    what -- "ведущий блок метаданных" --> c1["Его покрывает замыкающая копия, следующая обратная запись согласует"]
    what -- "замыкающий блок метаданных, или крах до него" --> t1["Старый CRC остаётся, пока чанк не прочитан или не записан обратно; чтение новых данных согласует его, и возвращённые старые данные не проходят CRC и восстанавливаются"]
    what -- "одна копия блока битовой карты" --> d1["Берётся другая копия, более нового поколения"]
    what -- "данные и обе копии метаданных" --> e1["Старые данные проходят после замены таблицы: слепое пятно, для скраба этапа коррекции"]
```

Покрыто [`test_lost_writes.py`](../../tests/test_lost_writes.py) (целиком); затравка —
[`test_corruption.py`](../../tests/test_corruption.py): `test_zeroed_chunk_is_detected`,
`test_chunk_copied_elsewhere_is_detected`, `test_sectors_swapped_inside_a_chunk_with_their_crcs_are_detected`,
`test_a_zeroed_region_with_its_chunks_written_is_rebuilt`, `test_a_region_shifted_whole_with_its_metadata_is_rebuilt`,
`test_a_chunk_from_another_device_is_detected`.
