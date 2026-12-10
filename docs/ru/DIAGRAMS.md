# Диаграммы

Ситуации из [ARCHITECTURE.md](ARCHITECTURE.md) в картинках, каждая с тестами, которые её покрывают. Термины — в
[глоссарии](ARCHITECTURE.md#глоссарий); тесты описаны в [TESTS.md](TESTS.md) и лежат в [`tests/`](../../tests).
`tools/check-docs.py` проверяет, что каждая диаграмма здесь разбирается.

## Стек

```mermaid
flowchart TB
    fs["Файловая система или приложение"]
    subgraph driver["dm-dcorr"]
        map["dcorr_map: ждёт, если должен, но никогда собственного нижнего bio"]
        cache["Кэш: 64 MiB грязных чанков"]
        worker["Воркер: обратная запись, flush, discard"]
        meta["Метаданные в RAM: 32 области, обе копии"]
        bitmap["Битовая карта записанных чанков, целиком в RAM"]
        reads["io_wq: нижние чтения и задания, работа с CRC"]
    end
    lower["Нижнее устройство, отформатированное dcorrsetup"]
    fs -- "bio, разрезанные device mapper по чанкам в 4 KiB" --> map
    map -- "записи, завершаются сразу" --> cache
    map -- "чтения чанков не из кэша" --> reads
    map -- "flush, FUA, discard" --> worker
    worker --> cache
    worker -- "задания" --> reads
    reads --> meta
    worker --> bitmap
    map -. "чанк никогда не записан: нули" .-> bitmap
    reads -- "данные и ведущие метаданные" --> lower
    worker -- "flush, замыкающие метаданные, битовая карта" --> lower
```

Покрыто всем набором; от начала до конца — [`test_data.py`](../../tests/test_data.py) (`test_roundtrip`,
`test_random_writes_match_a_reference_copy`), [`test_filesystem.py`](../../tests/test_filesystem.py) и
[`test_fio.py`](../../tests/test_fio.py).

## Формат

```mermaid
flowchart TB
    subgraph device["Нижнее устройство: группы одного размера, по умолчанию 1 GiB"]
        direction LR
        g0["группа 0"] --- g1["группа 1"] --- gdots["..."] --- glast["группа G-1, может быть короткой"]
    end
    subgraph group["Группа в 1 GiB"]
        direction LR
        header["заголовок, 1 MiB: суперблок, ведущая битовая карта этой группы, замыкающая битовая карта предыдущей, грязные полосы"] --- r0["регион 0"] --- rdots["..."] --- r255["регион 255"]
    end
    subgraph region["Регион i группы в 1 GiB, 4 MiB"]
        direction LR
        trail["замыкающая копия региона i-1, 128 секторов"] --- lead["ведущая копия региона i, 128 секторов"] --- slots["991 слот по 8 секторов"]
    end
    subgraph columns["Регионы группы в 32 колонках по 8, по умолчанию"]
        direction LR
        data["колонки с 0 по 29, регионы с 0 по 239: данные, в логическом порядке"] --- parity["колонки 30 и 31, регионы с 240 по 255: чётность P и Q, зарезервированы"]
    end
    device --> group --> region
    group --> columns
```

Покрыто [`test_data.py`](../../tests/test_data.py): `test_capacity_excludes_metadata_and_parity`,
`test_layout_of_the_chunks_at_the_borders`, `test_data_lands_at_the_layout_position`,
`test_metadata_is_written_outside_the_data`; [`test_superblock.py`](../../tests/test_superblock.py):
`test_dcorrsetup_gives_the_layout_of_the_tests`, `test_every_region_lies_where_the_layout_says`,
`test_data_never_lands_in_the_parity_columns_nor_outside_the_regions`,
`test_the_header_of_every_group_holds_its_superblock_and_bitmaps`.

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
`test_group_1_is_found_for_each_size_when_group_0_is_damaged`, `test_a_superblock_stored_as_data_does_not_win_the_probe`,
`test_the_copy_with_the_larger_generation_is_taken`, `test_a_device_of_another_size_is_refused`,
`test_a_wrong_field_in_both_copies_is_refused`; [`test_target.py`](../../tests/test_target.py):
`test_a_length_other_than_the_capacity_is_rejected`, `test_a_second_device_on_the_same_lower_device_is_refused`,
`test_a_copy_of_a_lower_device_in_use_is_refused`, `test_two_targets_of_one_table_on_one_lower_device_are_refused`;
[`test_lifecycle.py`](../../tests/test_lifecycle.py): `test_table_reload_under_load`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_the_superblock_of_every_other_group_is_checked`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_reload_after_a_failed_suspend_takes_the_bitmap_of_the_old_table`.

## Путь записи

```mermaid
sequenceDiagram
    participant Up as Верхний уровень
    participant Map as dcorr_map
    participant Cache as Кэш
    participant W as Воркер
    participant Meta as Область метаданных в RAM
    participant Low as Нижнее устройство
    Up->>Map: запись чанка или некоторых его секторов
    Map->>Cache: копия в элемент чанка
    Map-->>Up: сразу завершить
    Note over W: позже - по возрасту, под давлением или для flush, записи FUA, suspend
    W->>Cache: выбрать элемент, теперь он под обратной записью
    W->>W: ждать чтений чанка в полёте
    W->>W: барьер и согласование, если нужно, см. ниже
    W->>Meta: положить новые CRC в ведущую копию
    W->>Low: ведущий блок метаданных с FUA
    Low-->>W: долговечен
    W->>Low: данные
    Low-->>W: готово
    W->>Cache: освободить элемент, при первой обратной записи установить бит в RAM
    Note over W,Low: замыкающая копия и бит следуют со следующей синхронизацией
```

Покрыто [`test_cache.py`](../../tests/test_cache.py): `test_a_write_reaches_the_lower_device_on_a_flush`,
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

Чтение, чьё нижнее чтение отказало или чей сектор не прошёл CRC: стирание, которое воркер восстанавливает по
остальным членам полосы и её чётности (D42), с отложенными членами среди неизвестных, или отложенный член — по
чётности новых данных; в полосе, помеченной к пересчёту, — только значение, которое принимают обе копии CRC. Пересчёт
полосы или догон так же восстанавливает член, который не отложен и который он читает, начиная с шага, заново читающего
каждый член, который не отложен, до вычисления чётности; член, который восстановить нельзя, оставляет полосу
устаревшей вместо ошибки.

```mermaid
flowchart TD
    erasure(["Чтение со стиранием"]) --> worker["Воркер берёт его в начале прохода"]
    worker --> entry{"У чанка есть элемент в кэше?"}
    entry -- "да, его обратная запись отказала" --> eio["BLK_STS_IOERR, растёт rebuild_failed"]
    entry -- да --> later["Оставлено до прохода после его обратной записи"] --> worker
    entry -- нет --> ready["Дождаться заданий по полосе, записать обратно её грязные элементы чётности"]
    ready --> deferred{"Читаемый член отложен?"}
    deferred -- да --> fromnew["Заново прочитать отложенные члены, решить по чётности новых данных в RAM"] --> marked
    deferred -- нет --> reread["Заново прочитать каждый член, который не отложен: секторы чтения, не прошедшие чтение или CRC, — стирания"]
    reread --> solve{"На каждом смещении потерянных и отложенных членов данных не больше, чем осталось чётностей?"}
    solve -- нет --> eio
    solve -- да --> marked{"Полоса помечена к пересчёту?"}
    marked -- нет --> crc{"Каждое решённое значение принимает одна из копий CRC чанка?"}
    marked -- да --> both{"Каждое решённое значение принимают обе копии CRC, ни одна не потеряна?"}
    crc -- нет --> eio
    both -- нет --> eio
    crc -- да --> give(["Чтение получает данные; восстановленные секторы пишутся на место, их считает rebuilt"])
    both -- да --> give
```

Покрыто [`test_rebuild.py`](../../tests/test_rebuild.py) (целиком);
[`test_corruption.py`](../../tests/test_corruption.py): `test_data_corruption_is_rebuilt_and_written_in_place`,
`test_data_corruption_beyond_the_parity_fails_only_that_sector`, `test_crc_corruption_fails_only_that_sector`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_failed_data_sector_is_rebuilt_and_written_in_place`,
`test_a_failed_write_in_place_leaves_the_sector_to_rebuild_again`;
[`test_cache.py`](../../tests/test_cache.py): `test_a_dirty_sector_reads_while_a_clean_one_is_damaged`.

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

## Синхронизация

```mermaid
sequenceDiagram
    participant Up as Flush сверху
    participant W as Воркер
    participant Bm as Битовая карта
    participant Low as Нижнее устройство
    Up->>W: пустой flush или запись FUA
    W->>Low: записать обратно всё грязное, ждать
    W->>Low: flush
    Note over Low: записанные обратно данные долговечны
    W->>Bm: следующее поколение каждого изменённого блока
    W->>Low: первая копия каждого изменённого блока
    opt блок записан
        W->>Low: flush
    end
    Note over Low: бит на устройстве означает долговечные данные
    W-->>Up: завершить, с ошибкой, если не удался элемент или блок
    W->>Low: замыкающие метаданные записанных обратно чанков
    W->>Low: вторая копия каждого изменённого блока
    opt записан замыкающий блок метаданных или блок битовой карты
        W->>Low: flush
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
[`test_corruption.py`](../../tests/test_corruption.py): `test_a_sector_whose_copies_differ_is_read_before_it_is_written`,
`test_only_the_sectors_written_are_read_first`, `test_a_sector_matching_neither_copy_is_counted_before_it_is_written`;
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
`test_a_block_invalid_in_both_copies_makes_its_range_read_only`, `test_a_discard_touching_a_read_only_block_fails_whole`,
`test_a_reload_keeps_the_bits_the_old_table_sets`; [`test_lost_writes.py`](../../tests/test_lost_writes.py):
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
            W->>W: сбросить элементы его целых чанков, очистить их биты, учесть очистку
            W->>W: пометить их полосы к пересчёту
            W->>W: пометить чанки, чей бит был установлен, в области их региона, закреплённой
            W-->>Up: завершить - внизу записан только журнал
        end
    end
    Note over Low: на устройстве бит всё ещё установлен до следующей синхронизации
    Up->>Map: flush
    W->>Low: синхронизация - flush, первые копии битовой карты, flush
    W->>Low: нули в записи помеченных чанков, обе копии, затем flush
    Note over Low: с записями не совпадают никакие данные: в диапазоне только для чтения чанк не проходит проверку CRC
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
`test_a_discard_whose_write_of_the_log_fails_clears_nothing_more`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_discard_touching_a_read_only_block_fails_whole`,
`test_a_zeroed_chunk_in_a_read_only_block_never_reads_its_old_data`.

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

Покрыто [`test_discard.py`](../../tests/test_discard.py): `test_the_device_offers_discard_in_chunks_and_write_zeroes`,
`test_write_zeroes_reads_zeros_and_keeps_the_neighbours`, `test_write_zeroes_survives_recreating_the_device`,
`test_write_zeroes_over_data_in_the_cache`, `test_blkdiscard_z_zeroes_through_write_zeroes`,
`test_write_zeroes_inside_one_chunk_zeroes_only_its_sectors`; [`test_lower_errors.py`](../../tests/test_lower_errors.py):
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
```

Покрыто [`test_lower_errors.py`](../../tests/test_lower_errors.py) (целиком);
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_flush_fails_when_the_first_copy_of_a_block_fails_to_write`,
`test_a_second_copy_that_fails_to_write_is_counted`. Блок метаданных, не читающийся в одной копии после краха:
[Блок метаданных, восстановленный из одной копии](#блок-метаданных-восстановленный-из-одной-копии);
неудавшийся flush: [Неудавшийся flush нижнего устройства](#неудавшийся-flush-нижнего-устройства).

## Блок метаданных, восстановленный из одной копии

```mermaid
flowchart TD
    load["Копия блока метаданных не читается: заполнена в RAM из другой, помечена как заполненная"] --> due["Пора писать блок из RAM: ведущий — обратной записью, замыкающий — синхронизацией или согласованием"]
    due --> again{"Неудавшаяся копия снова читается?"}
    again -- да --> take["Берётся в RAM, блок пишется как обычно"]
    again -- нет --> check["Каждый чанк блока читается и сравнивается с читающейся копией"]
    check --> match{"Все совпадают? Кроме покрытого записью, записанных после flush, никогда не записанных, чётности"}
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
    what -- "данные и обе копии метаданных" --> e1["Старые данные проходят после замены таблицы: слепое пятно, для скрабинга этапа коррекции"]
```

Покрыто [`test_lost_writes.py`](../../tests/test_lost_writes.py) (целиком); затравка —
[`test_corruption.py`](../../tests/test_corruption.py): `test_zeroed_chunk_is_detected`,
`test_chunk_copied_elsewhere_is_detected`, `test_sectors_swapped_inside_a_chunk_with_their_crcs_are_detected`,
`test_a_zeroed_region_with_its_chunks_written_is_rebuilt`, `test_a_region_shifted_whole_with_its_metadata_is_rebuilt`,
`test_a_chunk_from_another_device_is_detected`.
