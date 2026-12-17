# Протокол

Правила протокола чётности и журнала ([D37](DECISIONS.md#d37-протокол-чётности-и-журнала)), каждое — в том
виде, как его формулирует TLA+ модель `model/Parity.tla` и как его выполняет драйвер; инварианты модели, которые они
сохраняют; и контрдиаграммы, каждая — история нарушенного правила, до ущерба. Термины — в
[глоссарии](ARCHITECTURE.md#глоссарий). `tools/check-docs.py` проверяет, что каждый отрывок модели находится в ней
слово в слово, где строка `\* ...` пропускает строки между двумя сериями; что каждая названная мутация есть в
`model/MUTATIONS` с названным инвариантом; и что каждая названная функция есть в своём файле.

Истории здесь используют один пример, тот же, что [конфигурация `M1.cfg`](../../model/cfg/parity/M1.cfg) модели: полоса S из 2 +
1, её члены данных A и B и её чётность P.

## Правила

### Бит до записи

Перед первой обратной записью данных или чётности в полосу, чей бит в журнале грязных полос очищен, воркер ставит бит
в RAM, пишет его блок журнала с FUA и ждёт этой записи
([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт 1). Чтения могут идти раньше: старые данные
read-modify-write читаются до того, как бит окажется на устройстве, а запись — только после. У блока журнала
одновременно одна запись, а блок, чья запись отказала, пишет снова следующая синхронизация.

```tla
SetLog(st) ==
    /\ Worker /\ ~logKnown[st] /\ logIO = <<>>
    /\ \/ \E d \in DataOf(st) : dent[d] # None \/ (d \in disc /\ bitRam[d])
       \/ \E p \in ParOf(st) : pent[p] # None
       \/ op[st] # None
    /\ logRam' = [logRam EXCEPT ![st] = TRUE]
    /\ logIO' = Append(logIO, logRam')
```

`logKnown` — бит, про который воркер знает, что он на устройстве ([LogKnownDurable](#logknowndurable)); чтение старых
данных ждёт его перед записью:

```tla
       ELSE /\ logKnown[st]
            /\ job' = [job EXCEPT ![d].phase = "write", ![d].old = r]
```

- **Сохраняет:** [LogCovers](#logcovers), [LogKnownDurable](#logknowndurable), [LogFresh](#logfresh).
- **Ломают:** [`writeback-before-log`](../../model/MUTATIONS) (LogCovers), см.
  [контрдиаграмму](#обратная-запись-раньше-журнала); [`two-log-writes`](../../model/MUTATIONS) (LogKnownDurable);
  [`log-failure-forgotten`](../../model/MUTATIONS) (LogFresh).
- **Тесты драйвера**, которые упали на изменении драйвера, ломающем правило ([Ловят ли тесты
  ошибки?](TESTS.md#ловят-ли-тесты-ошибки)): [`test_log.py`](../../tests/test_log.py):
  `test_a_write_back_waits_for_the_bit_of_its_stripe_on_the_device`,
  `test_a_stripe_written_back_stays_dirty_in_the_log_until_a_flush`,
  `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`,
  `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram`; [`test_crash.py`](../../tests/test_crash.py):
  `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`,
  `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`.
- **В драйвере:** `src/writeback.c`: `cache_write_back_chunks`, которая вызывает `src/stripe_log.c`: `stripe_log_set`.

### Очистка после чётности

Синхронизация очищает бит полосы, только когда та ничего не ждёт: после flush, который сделал её записанную обратно
чётность долговечной, и когда у неё нечего пересчитывать, нет ни элемента чётности, ни операции над полосой, ни
грязного элемента данных, ни отложенного члена ([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт
8).

```tla
Clearable(st) == /\ logRam[st] /\ ~resync[st] /\ op[st] = None /\ NoPar(st)
                  /\ \A d \in DataOf(st) : dent[d] = None /\ ~(d \in disc /\ bitRam[d])
                  /\ nent[st] = None
```

- **Сохраняет:** [LogCovers](#logcovers).
- **Ломают:** [`clear-before-parity`](../../model/MUTATIONS) (LogCovers), см.
  [контрдиаграмму](#очистка-раньше-чётности); [`clear-before-bits`](../../model/MUTATIONS) (LogCovers);
  [`clear-deferred`](../../model/MUTATIONS) (LogCovers).
- **Тесты драйвера:** [`test_crash.py`](../../tests/test_crash.py):
  `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`,
  `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`, и только на минимальных пулах, где вынужденные
  flush попадают между данными полосы и её чётностью; [`test_log.py`](../../tests/test_log.py):
  `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`, для помеченной или застрявшей полосы.
- **В драйвере:** `src/parity.c`: `cache_clear_log`.

### Пересчёт при первом resume

Первый resume каждой таблицы помечает к пересчёту каждую полосу, чей бит установлен в журнале на устройстве, и воркер
пересчитывает их сразу, не дожидаясь flush ([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт 9).

```tla
    /\ logRam' = logDur
    /\ logKnown' = logDur
\* ...
    /\ resync' = logDur
```

- **Сохраняет:** то, что LogCovers оставляет журналу: у полосы с установленным битом чётность может отставать от
  данных, и её пересчитывают раньше, чем этой чётностью пользуются.
- **Ломают:** пока ни одной мутации модели. LogCovers проверяется при крахе, до resume, так что этого правила он не
  видит; видели мутации драйвера, ниже.
- **Тесты драйвера:** [`test_log.py`](../../tests/test_log.py):
  `test_the_first_resume_recomputes_the_stripes_dirty_in_the_log`,
  `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`, `test_a_block_of_the_log_with_a_copy_invalid`;
  [`test_crash.py`](../../tests/test_crash.py): `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`.
- **В драйвере:** `src/parity.c`: `cache_resync_logged`.

### Элементы чётности из собственного пула

Элемент чётности держит дельту своей чётности или всю чётность. Элементы чётности — это отдельный пул, не элементы
данных, и записи сверху никогда их не берут. Перед обратной записью данных воркер берёт элементы, которых недостаёт
полосе, так что её завершение никогда не ждёт элемента; когда свободных нет, он пишет обратно грязные, а для этого
элемент не нужен ([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт 2).

```tla
DataFree == DataEntries - DataUsed
ParFree == ParEntries - ParUsed
\* ...
Lacking(st) == {p \in ParOf(st) : pent[p] = None}
CanGetPar(st) == ParFree >= Cardinality(Lacking(st))
GetPar(st) == [p \in ParSlots |-> IF p \in Lacking(st) THEN EmptyD ELSE pent[p]]
```

- **Сохраняет:** отсутствие deadlock\'ов: обратная запись никогда не ждёт элемента, который освободила бы только
  обратная запись.
- **Ломают:** [`parity-from-data-entries`](../../model/MUTATIONS) (deadlock).
- **Тесты драйвера:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_pool_of_one_stripe_serves_the_write_backs_of_many`, который зависал на минимальных пулах, когда воркер ждал
  пула, не записывая обратно грязные элементы.
- **В драйвере:** `src/parity.c`: `cache_parity_entry`, `cache_write_back_picked_parity`.

### Только проверенные старые данные

Read-modify-write строит дельту только на старых данных, прошедших свой CRC, и на нулях без чтения, если бит очищен;
старые данные, не прошедшие его, помечают полосу к пересчёту, и обратная запись идёт операцией над полосой
([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт 3).

```tla
    /\ IF r = Bad
       THEN /\ job' = [job EXCEPT ![d] = None]
            /\ dent' = [dent EXCEPT ![d].wb = FALSE]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
            /\ pent' = DropPar(st, job')
```

- **Сохраняет:** [NoGarbage](#nogarbage), [NoBadInParity](#nobadinparity).
- **Ломают:** [`unverified-old-data`](../../model/MUTATIONS) (NoGarbage), см.
  [контрдиаграмму](#дельта-на-повреждённых-старых-данных).
- **Тесты драйвера:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_rewrite_over_old_data_that_fails_its_crc_recomputes_the_stripe`.
- **В драйвере:** `src/parity.c`: `cache_write_back_rmw`.

### Дельта после записи

Дельта записи данных прибавляется к элементам чётности, только когда запись удалась, в её завершении; неудачная
запись не прибавляет ничего ([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт 3).

```tla
          /\ pent' = IF j.kind = "rmw" /\ ~resync[st]
                     THEN [p \in ParSlots |-> IF p \in ParOf(st)
                                              THEN AddDelta(pent[p], d[2], j.old, j.val)
                                              ELSE pent[p]]
                     ELSE pent
```

- **Сохраняет:** [NoGarbage](#nogarbage): дельта никогда не учитывается для данных, которых на устройстве может не быть.
- **Ломают:** [`failure-without-resync`](../../model/MUTATIONS) (NoGarbage), вместе с правилом ниже.
- **Тесты драйвера:** [`test_parity.py`](../../tests/test_parity.py): `test_a_failed_write_of_data_drops_its_delta`.
- **В драйвере:** `src/parity.c`: `cache_parity_settle`.

### Старая чётность проверена

Элемент чётности, который держит всю чётность, пишется как есть; тот, что держит дельту, — через read-modify-write
чётности: её старое значение проверяется своим CRC, нули, если её бит очищен. Дельты, пришедшие тем временем,
собираются в элементе для его следующей обратной записи
([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт 4).

```tla
    /\ IF r = Bad
       THEN /\ job' = [job EXCEPT ![p] = None]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
            /\ pent' = DropPar(st, job')
            /\ guard' = TRUE
       ELSE /\ job' = [job EXCEPT ![p].phase = "write", ![p].val = Apply(r, job[p].snap)]
```

- **Сохраняет:** [NoBadInParity](#nobadinparity), [NoGarbage](#nogarbage).
- **Ломают:** пока ни одной мутации модели.
- **Тесты драйвера:** [`test_parity.py`](../../tests/test_parity.py):
  `test_old_parity_that_fails_its_crc_has_its_stripe_recomputed`; [`test_cost.py`](../../tests/test_cost.py):
  `test_a_rewrite_reads_its_old_data_and_the_old_parity_only`,
  `test_the_deltas_of_many_writes_go_into_one_write_of_each_parity`.
- **В драйвере:** `src/parity.c`: `cache_write_back_parity`, `cache_finish_parity`.

### Пересчитана, никогда не починена дельтой

Когда устройство держит данные или чётность, на которых дельту строить нельзя, — обратная запись данных или чётности
отказала, старые данные или старая чётность не прошли CRC, — полоса помечается к пересчёту, её элементы чётности
выбрасывают то, что держат, и её пересчитывает операция над полосой. Дельта никогда не повторяется
([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт 6).

```tla
DropPar(st, jb) ==
    [p \in ParSlots |-> IF p \in ParOf(st) /\ pent[p] # None
                        THEN IF jb[p] # None THEN EmptyD ELSE None
                        ELSE pent[p]]
\* ...
          /\ resync' = [resync EXCEPT ![st] = TRUE]
          /\ pent' = DropPar(st, job')
          /\ failures' = failures + 1
```

- **Сохраняет:** [NoGarbage](#nogarbage), [AtRestConsistent](#atrestconsistent).
- **Ломают:** [`failure-without-resync`](../../model/MUTATIONS) (NoGarbage).
- **Тесты драйвера:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_failed_write_of_parity_has_its_stripe_recomputed_at_a_flush`,
  `test_old_parity_that_fails_its_crc_has_its_stripe_recomputed`, `test_a_failed_write_of_data_drops_its_delta`.
- **В драйвере:** `src/parity.c`: `cache_mark_resync`, `cache_finish_parity`.

### Одна на своей полосе

Операция над полосой вычисляет всю чётность полосы из её членов данных: грязные в кэше — оттуда, остальные читаются и
проверяются своими CRC. Больше ничего из полосы в это время в полёте нет: она ждёт обратных записей полосы, а они
ждут её. Вся чётность идёт в элементы чётности, затем члены, взятые из кэша, пишутся обратно, и чётность вместе с
ними ([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт 5).

```tla
StartRMW(d) ==
    LET st == d[1] IN
    /\ Worker /\ dent[d] # None /\ ~dent[d].wb /\ job[d] = None
    /\ bitRam[d] \/ logKnown[st]
    /\ ~resync[st] /\ op[st] = None /\ nent[st] = None
\* ...
StartOp(st, D) ==
    /\ Worker /\ op[st] = None /\ ~InFlight(st) /\ ~stuck[st]
```

- **Сохраняет:** [OpDataRight](#opdataright), [NoGarbage](#nogarbage).
- **Ломают:** [`rmw-during-recompute`](../../model/MUTATIONS) (OpDataRight), см.
  [контрдиаграмму](#дельта-во-время-пересчёта).
- **Тесты драйвера:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_stripe_operation_takes_no_neighbour_that_goes_by_read_modify_write`. Read-modify-write, отправленный во
  время операции над его полосой, был бы шагом, который модель отвергает в трассе любого теста (D40).
- **В драйвере:** `src/parity.c`: `cache_stripes_ready`, `cache_write_back_op`.

### Только проверенные члены

Операция над полосой вычисляет чётность только из членов, прошедших свои CRC. Не прошедший сначала восстанавливается
по чётности на устройстве и пишется на место, при пересчёте полосы или догоне; иначе полосу пересчитать нельзя (D37,
пункт 5; [D42](DECISIONS.md#d42-восстановление-при-чтении), пункт 4).

```tla
       ELSE IF r = Bad
       THEN /\ job' = [job EXCEPT ![d] = None]
            /\ op' = [op EXCEPT ![st] = None]
```

- **Сохраняет:** [OpDataRight](#opdataright), [NoBadInParity](#nobadinparity).
- **Ломают:** [`unverified-member`](../../model/MUTATIONS) (OpDataRight).
- **Тесты драйвера:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written`;
  [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_catch_up_rebuilds_a_member_not_deferred_and_writes_it_in_place`.
- **В драйвере:** `src/parity.c`: `cache_stripe_compute`, `cache_member_valid`.

### Полоса, которую нельзя пересчитать

Полоса, чей член отказал и не восстанавливается, пишет свои данные обратно без чётности, держит свой бит
установленным и пробуется снова после записи одного из её членов
([D37](DECISIONS.md#d37-протокол-чётности-и-журнала), пункт 7).

```tla
StartPlain(d) ==
    LET st == d[1] IN
    /\ Worker /\ resync[st] /\ dent[d] # None /\ ~dent[d].wb /\ job[d] = None
```

- **Сохраняет:** отсутствие deadlock\'ов: данные застрявшей полосы всё равно доходят до устройства.
- **Ломают:** [`stuck-blocks-data`](../../model/MUTATIONS) (deadlock), [`recompute-again`](../../model/MUTATIONS)
  (temporal), см. [Живость](#живость).
- **Тесты драйвера:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written`;
  [`test_defer.py`](../../tests/test_defer.py):
  `test_members_that_fail_their_crc_at_the_catch_up_beyond_m_minus_d_leave_the_stripe_stuck`.
- **В драйвере:** `src/parity.c`: `cache_write_back_plain`.

### Не больше D отложенных членов

Полоса держит не больше D отложенных членов, по D, действовавшему, когда отложили последний; группа, в которой
встретилась ошибка, попадает под охрану, с D = 0, пока таблицу не заменят ([D39](DECISIONS.md#d39-отложенная-чётность),
пункты 1, 3 и 5).

```tla
DNow == IF guard THEN 0 ELSE dlim
\* ...
    /\ Cardinality(Deferred(st) \cup {i}) <= DNow
```

- **Сохраняет:** [DeferWithinD](#deferwithind), а с ним и строгую защиту [DeferTracked](#defertracked).
- **Ломают:** [`defer-over-d`](../../model/MUTATIONS) (DeferWithinD), [`defer-under-guard`](../../model/MUTATIONS)
  (DeferWithinD).
- **Тесты драйвера:** [`test_defer.py`](../../tests/test_defer.py): `test_d_bounds_the_deferred_members_of_a_stripe`,
  `test_an_error_puts_its_group_under_guard_until_the_table_is_replaced`,
  `test_the_deferred_stripes_of_a_group_gone_under_guard_are_caught_up_first`,
  `test_a_lower_d_has_the_stripes_over_it_caught_up_first`.
- **В драйвере:** `src/parity.c`: `cache_stripe_kind`, `cache_guarded`.

### Догон из чётности новых данных

Догон читает члены, которые не отложены, проверяя их CRC, а отложенные берёт из чётности новых данных, не читая их.
Полоса, помеченная к пересчёту, читает их все: того, что с тех пор отказало или отброшено, в чётности новых данных
нет ([D39](DECISIONS.md#d39-отложенная-чётность), пункты 1 и 7).

```tla
                 got |-> [i \in DataIdx |->
                            IF <<st, i>> \in D THEN dent[<<st, i>>].v
                            ELSE IF i \in Deferred(st) /\ ~resync[st] THEN nent[st][i]
                            ELSE IF bitRam[<<st, i>>] THEN None ELSE Zero]]]
```

- **Сохраняет:** [OpDataRight](#opdataright).
- **Ломают:** [`catch-up-without-new-data`](../../model/MUTATIONS) (OpDataRight),
  [`resync-from-new-data`](../../model/MUTATIONS) (OpDataRight).
- **Тесты драйвера:** [`test_defer.py`](../../tests/test_defer.py):
  `test_the_catch_up_takes_the_deferred_members_from_the_parity_of_new_data`,
  `test_a_failed_deferred_write_has_its_stripe_recomputed`,
  `test_a_discard_of_a_deferred_member_has_its_stripe_recomputed`.
- **В драйвере:** `src/parity.c`: `cache_stripe_compute`.

### Отложенный член прочитан, прежде чем записан снова

Уже отложенный член при новой записи сначала читается, с проверкой CRC, чтобы вычесть его прежнее значение из
чётности новых данных; не прошедший CRC помечает полосу к пересчёту ([D39](DECISIONS.md#d39-отложенная-чётность), пункты
1 и 7).

```tla
            /\ nent' = IF nent[st] = None THEN nent
                       ELSE [nent EXCEPT ![st][d[2]] = IF r = nent[st][d[2]] THEN job[d].val ELSE Garbage]
```

- **Сохраняет:** [NewMatches](#newmatches).
- **Ломают:** [`rewrite-keeps-new-data`](../../model/MUTATIONS) (NewMatches).
- **Тесты драйвера:** [`test_defer.py`](../../tests/test_defer.py):
  `test_a_member_deferred_already_is_read_before_it_changes_the_parity_of_new_data`,
  `test_a_deferred_member_that_fails_its_crc_when_read_again_has_its_stripe_recomputed`,
  `test_a_chunk_written_in_part_is_read_before_it_is_deferred`.
- **В драйвере:** `src/parity.c`: `cache_write_back_defer`.

### Каждая отложенная полоса догнана

Полоса с отложенными членами догоняется, даже когда обратно писать нечего: предела по времени нет, но воркер делает
это, когда ему больше нечего делать, сразу — пока занята половина пула чётности новых данных, и для каждой полосы при
suspend ([D39](DECISIONS.md#d39-отложенная-чётность), пункт 6).

```tla
    /\ resync[st] \/ nent[st] # None \/ (D # {} /\ ~rmwOnly[st])
```

- **Сохраняет:** [Живость](#живость): устройство успокаивается, и каждый бит журнала очищен.
- **Ломают:** [`never-catch-up`](../../model/MUTATIONS) (temporal).
- **Тесты драйвера:** [`test_defer.py`](../../tests/test_defer.py):
  `test_a_deferred_write_back_leaves_the_parity_to_the_catch_up` и остальные тесты, которые ждут догона при
  простаивающем воркере, всего 9.
- **В драйвере:** `src/parity.c`: `cache_catch_up`.

### Восстановление ждёт чётности

Восстановление при чтении ждёт, пока в полосе ничего не будет в полёте, и сначала пишет обратно её грязные элементы
чётности, чтобы чётность на устройстве кодировала данные на нём ([D42](DECISIONS.md#d42-восстановление-при-чтении)).

```tla
Rebuild(d) ==
    LET st == d[1] IN
    /\ Worker /\ dent[d] = None /\ job[d] = None /\ bitRam[d] /\ ReadOf(d) = Bad
    /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st) /\ PlaceFree
```

- **Сохраняет:** [RebuildRight](#rebuildright).
- **Ломают:** [`rebuild-with-pending-parity`](../../model/MUTATIONS) (RebuildRight), см.
  [контрдиаграмму](#восстановление-раньше-чётности).
- **Тесты драйвера:** [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_chunk_with_new_data_in_the_cache_is_rebuilt_after_its_write_back`.
- **В драйвере:** `src/rebuild.c`: `cache_rebuild_ready`.

### Значение — только если его принимает CRC

Восстановленное значение берётся, только если его принимает CRC члена. В полосе, помеченной к пересчёту, чья чётность
может отставать от данных, пока замыкающая копия ещё принимает данные до последней записи, — только если его
принимают обе копии или, для сектора, записанного обратно после последней синхронизации, ведущая
([D42](DECISIONS.md#d42-восстановление-при-чтении), [D44](DECISIONS.md#d44-восстановление-с-отброшенным-членом)).

```tla
Accept(d, r) == r \in crc[d] /\ (resync[d[1]] => crc[d] = {r} \/ fresh[d] = r)
Rebuilt(d) == {r \in Rebuilds(d) : Accept(d, r)}
```

- **Сохраняет:** [RebuildRight](#rebuildright), а с ним
  [FR1](REQUIREMENTS.md#fr1-повреждённые-данные-никогда-не-выдаются-за-верные); [FreshRight](#freshright): сектор
  считается записанным обратно после последней синхронизации, только если его запись удалась, и после краха уже не
  считается.
- **Ломают:** [`rebuild-unchecked`](../../model/MUTATIONS) (RebuildRight),
  [`rebuild-ambiguous-crc`](../../model/MUTATIONS) (RebuildRight), [`fresh-kept-at-crash`](../../model/MUTATIONS)
  (FreshRight), [`fresh-at-failed-write`](../../model/MUTATIONS) (FreshRight).
- **Тесты драйвера:** [`test_corruption.py`](../../tests/test_corruption.py):
  `test_crc_corruption_fails_only_that_sector` и остальные тесты, где данные и CRC расходятся навсегда;
  [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_stripe_to_recompute_is_rebuilt_only_where_both_copies_of_the_crc_accept`,
  `test_a_member_written_back_since_the_sync_is_rebuilt_by_its_leading_copy`,
  `test_a_stripe_to_recompute_does_not_rebuild_a_chunk_with_a_copy_of_its_crc_lost`.
- **В драйвере:** `src/rebuild.c`: `cache_rebuild_take`.

### Отложенные члены неизвестны

Чётность на устройстве кодирует старые данные отложенных членов, поэтому член, который не отложен, решается с ними
среди неизвестных, в пределах строгой защиты m − D; отложенный член решается по чётности новых данных
([D42](DECISIONS.md#d42-восстановление-при-чтении), [D39](DECISIONS.md#d39-отложенная-чётность)).

```tla
        U == LostData(st) \cup Deferred(st)
\* ...
    IF d[2] \in Deferred(st) THEN {FromNew(d)}
    ELSE Solve(U, zeros)
```

- **Сохраняет:** [StrictRebuild](#strictrebuild).
- **Ломают:** [`rebuild-deferred-from-parity`](../../model/MUTATIONS) (StrictRebuild), см.
  [контрдиаграмму](#отложенный-член-по-чётности-на-устройстве); [`deferred-not-erased`](../../model/MUTATIONS)
  (StrictRebuild).
- **Тесты драйвера:** [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_deferred_member_is_rebuilt_from_the_parity_of_new_data`,
  `test_a_member_not_deferred_has_the_deferred_ones_among_its_unknowns`.
- **В драйвере:** `src/rebuild.c`: `cache_rebuild_chunk`.

### Отброшенные члены пробуются

В полосе, помеченной к пересчёту, чётность может ещё кодировать данные членов, которые с тех пор очистил discard.
Сектор, который не восстановила первая попытка, пробуется со всеми ними среди неизвестных, затем с каждым по его
записи метаданных, затем и с теми, у кого надгробие, среди неизвестных
([D44](DECISIONS.md#d44-восстановление-с-отброшенным-членом)).

```tla
         \cup (IF resync[st]
               THEN Solve(U \cup C, zeros) \cup Solve(U \cup Damaged, below)
                    \cup Solve(U \cup Damaged \cup Tombs, below)
               ELSE {})
```

- **Сохраняет:** [DiscardRebuild](#discardrebuild).
- **Ломают:** [`discarded-not-read`](../../model/MUTATIONS) (DiscardRebuild),
  [`damaged-below-known`](../../model/MUTATIONS) (DiscardRebuild),
  [`tombstones-never-unknown`](../../model/MUTATIONS) (DiscardRebuild).
- **Тесты драйвера:** [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_member_is_rebuilt_with_the_discarded_ones_its_parity_still_encodes`,
  `test_a_discarded_member_is_read_quietly`, `test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes`.
- **В драйвере:** `src/rebuild.c`: `cache_rebuild_cleared`.

### Discard помечает свою полосу, после журнала

Discard записанного члена сначала ставит бит его полосы в журнале на устройстве, затем очищает бит члена и помечает
полосу к пересчёту, который берёт член как нули; копии его CRC остаются до синхронизации, которая делает очистку
долговечной ([D43](DECISIONS.md#d43-discard-и-write-zeroes-с-чётностью)).

```tla
    /\ bitRam[d] => logKnown[st]
    /\ disc' = disc \ {d}
    /\ dent' = [dent EXCEPT ![d] = None]
    /\ IF bitRam[d]
       THEN /\ bitRam' = [bitRam EXCEPT ![d] = FALSE]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
```

- **Сохраняет:** [LogCovers](#logcovers), [AtRestConsistent](#atrestconsistent), [CrcCovers](#crccovers),
  [DiscardRebuild](#discardrebuild).
- **Ломают:** [`discard-before-log`](../../model/MUTATIONS) (LogCovers), [`discard-unmarked`](../../model/MUTATIONS)
  (AtRestConsistent), [`discard-zeroes-crc`](../../model/MUTATIONS) (CrcCovers),
  [`discard-drops-new-data`](../../model/MUTATIONS) (DiscardRebuild).
- **Тесты драйвера:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_discard_has_its_stripe_recomputed_at_the_next_write_back`,
  `test_a_discard_alone_has_its_stripe_recomputed_at_the_next_flush`; [`test_log.py`](../../tests/test_log.py):
  `test_a_discard_logs_the_stripes_of_the_members_written_alone`; [`test_crash.py`](../../tests/test_crash.py):
  `test_a_stripe_with_a_member_discarded_is_dirty_until_its_parity_follows`.
- **В драйвере:** `src/cache.c`: `cache_discard_part`.

### Надгробие, пока не последует чётность

Синхронизация, которая делает очистку discard долговечной, ставит в запись метаданных члена надгробие, а не нули,
пока чётность его полосы на устройстве ещё может кодировать его данные; более поздняя синхронизация заменяет его
нулями, когда пересчитанная чётность долговечна или у полосы не осталось данных
([D44](DECISIONS.md#d44-восстановление-с-отброшенным-членом)).

```tla
Recomputed(st) == ~resync[st] /\ op[st] = None /\ NoPar(st)
Zeroable(st) == Recomputed(st) \/ Cleared(st) = DataIdx
Zeroing == {d \in DataSlots : ~bitRam[d] /\ crc[d] # {} /\ Zeroable(d[1])}
Synced(clean) ==
    [d \in DataSlots |-> IF bitRam[d] THEN {dur[d]}
                         ELSE IF crc[d] = {} \/ d \in clean THEN {}
                         ELSE {Tomb}]
```

- **Сохраняет:** [DiscardRebuild](#discardrebuild).
- **Ломают:** [`no-tombstone`](../../model/MUTATIONS) (DiscardRebuild), см.
  [контрдиаграмму](#нули-вместо-надгробия); [`tombstone-dropped-early`](../../model/MUTATIONS)
  (DiscardRebuild).
- **Тесты драйвера:** [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes`,
  `test_the_tombstones_go_once_the_stripe_has_no_data_left`.
- **В драйвере:** `src/parity.c`: `cache_tomb`, `cache_zero_tombs`.

## Инварианты

### NoGarbage

Никакая чётность никогда не обновляется чужой дельтой: ни на устройстве, ни в её элементе, ни в записи в полёте.

```tla
NoGarbage ==
    /\ \A p \in ParSlots :
         /\ dur[p] # Garbage /\ vol[p] # Garbage /\ pent[p] # Garbage
         /\ job[p] # None => job[p].val # Garbage /\ job[p].snap # Garbage
```

- **Сохраняют:** [Только проверенные старые данные](#только-проверенные-старые-данные), [Дельта после
  записи](#дельта-после-записи), [Старая чётность проверена](#старая-чётность-проверена), [Пересчитана, никогда не
  починена дельтой](#пересчитана-никогда-не-починена-дельтой).
- **Ломают:** [`unverified-old-data`](../../model/MUTATIONS) (NoGarbage),
  [`failure-without-resync`](../../model/MUTATIONS) (NoGarbage).
- **Тесты драйвера:** те из [`test_parity.py`](../../tests/test_parity.py), что вычисляют чётность данных на
  устройстве в Python и сравнивают её с чётностью там.

### NoBadInParity

Чётность вычисляется только из данных, прошедших свой CRC.

```tla
NoBadInParity ==
    \A p \in ParSlots :
        /\ ~HasBad(dur[p]) /\ ~HasBad(vol[p])
        /\ pent[p] \notin {None, Garbage} /\ pent[p].kind = "full" => ~HasBad(pent[p].v)
        /\ job[p] # None => ~HasBad(job[p].val)
```

- **Сохраняют:** [Только проверенные старые данные](#только-проверенные-старые-данные), [Старая чётность
  проверена](#старая-чётность-проверена).
- **Ломают:** ни одна мутация модели сама по себе: те, что пускают повреждённые данные в чётность, раньше ломают
  NoGarbage или OpDataRight.

### AtRestConsistent

У полосы, в которой ничего не ждёт, — не помеченной, без операции над полосой, без ничего в полёте и без элемента
чётности, — чётность совпадает с данными, так что потерянный член восстанавливается по остальным.

```tla
AtRest(st) == ~resync[st] /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st) /\ nent[st] = None
AtRestConsistent ==
    Up => \A st \in Stripes : AtRest(st) => Consistent(st, bitRam, [s \in Slots |-> View(s)])
```

- **Сохраняют:** все правила чётности вместе.
- **Ломают:** [`discard-unmarked`](../../model/MUTATIONS) (AtRestConsistent),
  [`resync-empty-written`](../../model/MUTATIONS) (AtRestConsistent).
- **Тесты драйвера:** те из [`test_parity.py`](../../tests/test_parity.py) и
  [`test_log.py`](../../tests/test_log.py), что сравнивают чётность с данными на устройстве после flush.

### OpDataRight

Пока идёт операция над полосой, каждый взятый ею член содержит те данные, которые для него держит устройство или кэш,
так что вычисленная чётность — чётность этой полосы.

```tla
OpDataRight ==
    Up => \A st \in Stripes : op[st] # None =>
        \A i \in DataIdx : LET g == op[st].got[i] IN
            g = None \/ <<st, i>> \in op[st].D \/ g = Want(<<st, i>>)
```

- **Сохраняют:** [Одна на своей полосе](#одна-на-своей-полосе), [Только проверенные
  члены](#только-проверенные-члены), [Догон из чётности новых данных](#догон-из-чётности-новых-данных).
- **Ломают:** [`rmw-during-recompute`](../../model/MUTATIONS) (OpDataRight),
  [`unverified-member`](../../model/MUTATIONS) (OpDataRight), [`catch-up-without-new-data`](../../model/MUTATIONS)
  (OpDataRight), [`resync-from-new-data`](../../model/MUTATIONS) (OpDataRight).

### DeferWithinD

Ни одна полоса не держит отложенных членов больше, чем было D, когда отложили последний из них; после ошибки — ни
одного.

```tla
DeferWithinD == \A st \in Stripes : Cardinality(Deferred(st)) <= dcap[st]
```

- **Сохраняют:** [Не больше D отложенных членов](#не-больше-d-отложенных-членов).
- **Ломают:** [`defer-over-d`](../../model/MUTATIONS) (DeferWithinD), [`defer-under-guard`](../../model/MUTATIONS)
  (DeferWithinD).

### DeferTracked

Строгая защита: в полосе, где ждут только отложенные записи, каждый член данных, который отличается от того, что
кодирует её чётность, отложен, так что остальные сохраняют m − D.

```tla
DeferTracked ==
    Up => \A st \in Stripes : OnlyDeferred(st) =>
        LET data == DataView(st, bitRam, [s \in Slots |-> View(s)]) IN
        \A p \in ParOf(st) :
            LET par == ParView(p, bitRam, [s \in Slots |-> View(s)]) IN
            par # Garbage /\ {i \in DataIdx : par[i] # data[i]} \subseteq Deferred(st)
```

- **Сохраняют:** [Не больше D отложенных членов](#не-больше-d-отложенных-членов) и правила read-modify-write.
- **Ломают:** ни одна мутация модели сама по себе.

### NewMatches

Защита новых данных: чётность новых данных держит то, что было записано в каждый отложенный член, даже если
устройство это с тех пор потеряло.

```tla
NewMatches ==
    Up => \A st \in Stripes : nent[st] # None /\ ~resync[st] =>
        \A i \in Deferred(st) : nent[st][i] = Written(<<st, i>>)
```

- **Сохраняют:** [Отложенный член прочитан, прежде чем записан
  снова](#отложенный-член-прочитан-прежде-чем-записан-снова).
- **Ломают:** [`rewrite-keeps-new-data`](../../model/MUTATIONS) (NewMatches).

### Живость

При справедливости воркера и устройства каждая обратная запись заканчивается, а когда записи сверху прекращаются,
устройство успокаивается: каждый элемент записан обратно, а каждый бит журнала очищен, кроме битов полос, которые
пересчитать нельзя. Проверяется конфигурацией `Live.cfg`, а с отложенной чётностью — `Lived.cfg`, которую TLC пока
только симулирует, до полной проверки на машине, где больше памяти.

```tla
WritebackEnds ==
    \A d \in DataSlots : (dent[d] # None /\ dent[d].wb) ~> (dent[d] = None \/ ~dent[d].wb)
Settles == <>[]Quiet
```

- **Сохраняют:** [Полоса, которую нельзя пересчитать](#полоса-которую-нельзя-пересчитать), [Каждая отложенная полоса
  догнана](#каждая-отложенная-полоса-догнана).
- **Ломают:** [`recompute-again`](../../model/MUTATIONS) (temporal), [`never-catch-up`](../../model/MUTATIONS)
  (temporal); отсутствие deadlock\'ов: [`parity-from-data-entries`](../../model/MUTATIONS) (deadlock),
  [`stuck-blocks-data`](../../model/MUTATIONS) (deadlock).

### RebuildRight

Значение, восстановленное при чтении, которое оно пишет на место, — это данные члена.

```tla
RebuildRight ==
    Up => \A d \in DataSlots : job[d] # None /\ job[d].kind = "repair" => job[d].val = View(d)
```

- **Сохраняют:** [Восстановление ждёт чётности](#восстановление-ждёт-чётности), [Значение — только если его принимает
  CRC](#значение--только-если-его-принимает-crc).
- **Ломают:** [`rebuild-with-pending-parity`](../../model/MUTATIONS) (RebuildRight),
  [`rebuild-unchecked`](../../model/MUTATIONS) (RebuildRight), [`rebuild-ambiguous-crc`](../../model/MUTATIONS)
  (RebuildRight).

### StrictRebuild

Строгая защита: потерянный член данных полосы, в которой ждут только отложенные записи, восстанавливается, пока её
стираний, потерянных чётностей и отложенных членов не больше m; отложенный член — всегда, по чётности новых данных.

```tla
StrictRebuild ==
    Up => \A d \in DataSlots :
        LET st == d[1] IN
        (/\ bitRam[d] /\ ReadOf(d) = Bad /\ ~resync[st]
         /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st)
         /\ WithinProtection(d)) => View(d) \in Rebuilt(d)
```

- **Сохраняют:** [Отложенные члены неизвестны](#отложенные-члены-неизвестны).
- **Ломают:** [`rebuild-deferred-from-parity`](../../model/MUTATIONS) (StrictRebuild),
  [`deferred-not-erased`](../../model/MUTATIONS) (StrictRebuild).

### DiscardRebuild

Восстановление с отброшенным членом: в полосе, с которой, с тех пор как она была в покое, случались только discard
или в которой ждали только отложенные записи, потерянный член данных, чьи копии CRC согласны, восстанавливается, в
том числе после синхронизации или краха, пока чётностей хватает на неизвестные одной из попыток.

```tla
DiscardRebuild ==
    Up => \A d \in DataSlots :
        LET st == d[1]
            U == LostData(st) \cup Deferred(st)
            C == Cleared(st) \ U
            Lost == {j \in C : j \in held[st] /\ ReadOf(<<st, j>>) = Bad}
            Tombs == {j \in C : crc[<<st, j>>] = {Tomb}}
            good == Cardinality(GoodPar(st)) IN
        (/\ bitRam[d] /\ ReadOf(d) = Bad /\ crc[d] = {View(d)}
         /\ resync[st] /\ held[st] # None
         /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st)
         /\ \/ d[2] \in Deferred(st)
            \/ Cardinality(U \cup C) <= good
            \/ /\ \A j \in C \ held[st] : crc[<<st, j>>] = {}
               /\ \/ Lost \cap Tombs = {} /\ Cardinality(U \cup Lost) <= good
                  \/ Cardinality(U \cup Lost \cup Tombs) <= good)
        => View(d) \in Rebuilt(d)
```

- **Сохраняют:** [Отброшенные члены пробуются](#отброшенные-члены-пробуются), [Надгробие, пока не последует
  чётность](#надгробие-пока-не-последует-чётность), [Discard помечает свою полосу, после
  журнала](#discard-помечает-свою-полосу-после-журнала).
- **Ломают:** [`discarded-not-read`](../../model/MUTATIONS) (DiscardRebuild),
  [`damaged-below-known`](../../model/MUTATIONS) (DiscardRebuild),
  [`tombstones-never-unknown`](../../model/MUTATIONS) (DiscardRebuild), [`no-tombstone`](../../model/MUTATIONS)
  (DiscardRebuild), [`tombstone-dropped-early`](../../model/MUTATIONS) (DiscardRebuild),
  [`discard-drops-new-data`](../../model/MUTATIONS) (DiscardRebuild).

### CrcCovers

Копии CRC члена принимают его данные, кроме времени, когда запись в него в полёте; член, чей бит очищен, читается как
нули без проверки.

```tla
CrcCovers == Up => \A d \in DataSlots : job[d] = None /\ bitRam[d] => View(d) \in crc[d]
```

- **Сохраняют:** [Discard помечает свою полосу, после журнала](#discard-помечает-свою-полосу-после-журнала).
- **Ломают:** [`discard-zeroes-crc`](../../model/MUTATIONS) (CrcCovers).

### FreshRight

Член данных, записанный обратно после последней синхронизации, держит это значение, что позволяет ведущей копии его
CRC решать восстановление в помеченной полосе.

```tla
FreshRight == Up => \A d \in DataSlots : fresh[d] # None => fresh[d] = View(d)
```

- **Сохраняют:** [Значение — только если его принимает CRC](#значение--только-если-его-принимает-crc).
- **Ломают:** [`fresh-kept-at-crash`](../../model/MUTATIONS) (FreshRight),
  [`fresh-at-failed-write`](../../model/MUTATIONS) (FreshRight).

### LogFresh

Когда ни одной записи журнала нет в полёте и ни одна не отказала после последней удавшейся, устройство держит журнал
из RAM.

```tla
LogFresh == Up /\ logIO = <<>> /\ ~logStale => logDur = logRam
```

- **Сохраняют:** [Бит до записи](#бит-до-записи).
- **Ломают:** [`log-failure-forgotten`](../../model/MUTATIONS) (LogFresh).

### LogCovers

После краха у каждой полосы, чей бит в журнале на устройстве очищен, чётность там совпадает с данными: все остальные
полосы покрывает журнал.

```tla
LogCovers ==
    mode = "down" => \A st \in Stripes : ~logDur[st] => Consistent(st, bitDur, dur)
```

- **Сохраняют:** [Бит до записи](#бит-до-записи), [Очистка после чётности](#очистка-после-чётности).
- **Ломают:** [`clear-before-parity`](../../model/MUTATIONS) (LogCovers),
  [`clear-before-bits`](../../model/MUTATIONS) (LogCovers), [`writeback-before-log`](../../model/MUTATIONS)
  (LogCovers), [`defer-before-log`](../../model/MUTATIONS) (LogCovers), [`clear-deferred`](../../model/MUTATIONS)
  (LogCovers), [`op-write-before-log`](../../model/MUTATIONS) (LogCovers),
  [`sync-bits-fail-goes-on`](../../model/MUTATIONS) (LogCovers), [`par-send-during-sync`](../../model/MUTATIONS)
  (LogCovers), [`discard-before-log`](../../model/MUTATIONS) (LogCovers).
- **Тесты драйвера**, которые проверяют это в каждой точке прогона: [`test_crash.py`](../../tests/test_crash.py):
  `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`,
  `test_a_stripe_with_a_member_discarded_is_dirty_until_its_parity_follows`; они воспроизводят записи прогона одну за
  другой и после каждой проверяют все полосы, чистые в журнале.

### LogKnownDurable

Воркер полагается на бит журнала, только когда тот на устройстве.

```tla
LogKnownDurable == Up => \A st \in Stripes : logKnown[st] => logDur[st]
```

- **Сохраняют:** [Бит до записи](#бит-до-записи).
- **Ломают:** [`two-log-writes`](../../model/MUTATIONS) (LogKnownDurable).

## Контрдиаграммы

### Восстановление раньше чётности

Нарушено правило [Восстановление ждёт чётности](#восстановление-ждёт-чётности): восстановление A не ждёт элемента
чётности S. Мутация [`rebuild-with-pending-parity`](../../model/MUTATIONS), которая ломает RebuildRight.

```mermaid
sequenceDiagram
    participant Up as Сверху
    participant W as Воркер
    participant Low as Нижнее устройство
    Note over Low: A0, B, P от A0 и B, синхронизированы
    Up->>W: записать A1 поверх A0
    W->>Low: A1 записан, с ним его ведущий CRC
    Note over W: P ждёт в своём элементе
    Note over Low: A1 повреждён
    Up->>W: прочитать A
    W->>Low: A сразу восстановлен по B и P
    Note over W,Low: нарушено: P ещё кодирует A0
    Note over W: A0 проходит замыкающую копию своего CRC
    W-->>Up: A0, старые данные, как верные
```

Ущерб: чтение получает данные до последней записи как верные, а это нарушает
[FR1](REQUIREMENTS.md#fr1-повреждённые-данные-никогда-не-выдаются-за-верные). По правилу воркер сначала пишет P
обратно, и восстановление даёт A1.

### Отложенный член по чётности на устройстве

Нарушено правило [Отложенные члены неизвестны](#отложенные-члены-неизвестны): отложенный член восстанавливается по
чётности на устройстве. Мутация [`rebuild-deferred-from-parity`](../../model/MUTATIONS), которая ломает
StrictRebuild.

```mermaid
sequenceDiagram
    participant Up as Сверху
    participant W as Воркер
    participant Low as Нижнее устройство
    Note over Low: A0, B, P от A0 и B
    Up->>W: записать A1 поверх A0
    W->>Low: A1 записан один, отложен
    Note over W: чётность новых данных держит A1
    Note over Low: A1 повреждён
    Up->>W: прочитать A
    W->>Low: A восстановлен по B и P
    Note over W,Low: нарушено: P кодирует A0
    alt до следующей синхронизации
        Note over W: A0 проходит замыкающую копию
        W-->>Up: A0, старые данные, как верные
    else после неё
        Note over W: обе копии отвергают A0
        W-->>Up: EIO
    end
```

Ущерб: до следующей синхронизации чтение получает старые данные как верные, а это нарушает
[FR1](REQUIREMENTS.md#fr1-повреждённые-данные-никогда-не-выдаются-за-верные); после неё A потерян, хотя отложенный
член всегда можно восстановить по чётности новых данных. По правилу A решается по чётности новых данных и равен A1.

### Нули вместо надгробия

Нарушено правило [Надгробие, пока не последует чётность](#надгробие-пока-не-последует-чётность): синхронизация,
которая делает очистку discard долговечной, обнуляет запись метаданных члена, хотя его полоса не пересчитана. Мутация
[`no-tombstone`](../../model/MUTATIONS), которая ломает DiscardRebuild.

```mermaid
sequenceDiagram
    participant Up as Сверху
    participant W as Воркер
    participant Low as Нижнее устройство
    Note over Low: A, B0, P от A и B0, синхронизированы
    Up->>W: discard B
    W->>Low: бит S установлен в журнале, B очищен, S помечена
    Note over W: синхронизация переполненных областей, до пересчёта
    W->>Low: нули в запись метаданных B
    Note over W,Low: нарушено: P ещё кодирует B0
    Note over Low: A повреждён
    Up->>W: прочитать A
    W->>Low: попытка 1, B как нули: отвергнуто
    W->>Low: попытка 2, B неизвестен: два неизвестных, одна чётность
    W->>Low: попытка 3, B по своей записи: нули, отвергнуто
    W-->>Up: EIO
```

Ущерб: A потерян, хотя B0 ещё лежит внизу и P его кодирует. По правилу запись метаданных B держит надгробие, попытка
3 берёт B0 без проверки, и A восстанавливается. Пересчёт, который исправил бы S, встречает тот же повреждённый A и
оставляет S застрявшей.

### Дельта во время пересчёта

Нарушено правило [Одна на своей полосе](#одна-на-своей-полосе): read-modify-write члена B идёт, пока операция над
полосой пересчитывает S. Мутация [`rmw-during-recompute`](../../model/MUTATIONS), которая ломает OpDataRight.

```mermaid
sequenceDiagram
    participant Up as Сверху
    participant W as Воркер
    participant Low as Нижнее устройство
    Note over W: S помечена, начинается операция над полосой
    W->>Low: прочитать B0 для пересчёта
    Up->>W: записать B1 поверх B0
    W->>Low: read-modify-write члена B: B1 записан
    Note over W,Low: нарушено: над S идёт её операция
    W->>Low: P вычислена из A и B0, записана
    Note over W: дельта B потеряна под целой чётностью
    Note over Low: P кодирует B0, в B лежит B1, S чистая после синхронизации
    Note over Low: позже повреждён A
    Up->>W: прочитать A
    W->>Low: A восстановлен по B1 и P
    Note over W: не проходит CRC A
    W-->>Up: EIO
```

Ущерб: A потерян в пределах избыточности S, а P неверна, и ничто не помечает S. Неверен только порядок шагов:
неизвестно ни одного теста драйвера, который поймал бы это по тому, что находит в конце; модель ловит, и она отвергла
бы трассу теста, который встретил бы такой порядок (D40).

### Дельта на повреждённых старых данных

Нарушено правило [Только проверенные старые данные](#только-проверенные-старые-данные): read-modify-write берёт для
дельты старые данные, не прошедшие свой CRC. Мутация [`unverified-old-data`](../../model/MUTATIONS), которая ломает
NoGarbage.

```mermaid
sequenceDiagram
    participant Up as Сверху
    participant W as Воркер
    participant Low as Нижнее устройство
    Note over Low: A0 портится и становится X
    Up->>W: записать A1 поверх A0
    W->>Low: прочитать старый A: X
    Note over W: X не проходит CRC, но всё равно взят
    W->>Low: A1 записан
    W->>Low: записана P плюс X плюс A1
    Note over Low: P не кодирует ни A0, ни A1
    Note over Low: позже повреждён B
    Up->>W: прочитать B
    W->>Low: B восстановлен по A1 и P
    Note over W: не проходит CRC B
    W-->>Up: EIO
```

Ущерб: B потерян в пределах избыточности S, как в контрдиаграмме [Очистка раньше чётности](#очистка-раньше-чётности),
и ни синхронизация, ни flush не исправят P, так как S не помечена: P остаётся неверной, пока операция над полосой не
пересчитает S по другой причине. По правилу X помечает S, и операция над полосой вычисляет P из A1 в кэше и
прочитанного B.

### Очистка раньше чётности

Нарушено правило [Очистка после чётности](#очистка-после-чётности): синхронизация очищает бит S, пока элемент
чётности P ещё ждёт своей обратной записи. Мутация [`clear-before-parity`](../../model/MUTATIONS), которая ломает
LogCovers.

```mermaid
sequenceDiagram
    participant Up as Сверху
    participant W as Воркер
    participant Low as Нижнее устройство
    Up->>W: записать A1 поверх A0
    W->>Low: бит S установлен, журнал с FUA
    W->>Low: A1 записан, P ждёт в своём элементе
    Up->>W: flush
    W->>Low: бит S очищен
    Note over W,Low: нарушено: P ещё ждёт
    Note over Low: крах: A1, P от A0 и B, S чистая
    W->>W: resume: S не помечена, пересчёта нет
    Note over Low: позже повреждён B
    Up->>W: прочитать B
    W->>Low: B восстановлен по A1 и P
    Note over W: не проходит CRC B
    W-->>Up: EIO
```

Ущерб: B потерян, хотя один потерянный член — в пределах избыточности S. Неверных данных никто не получает, так как
CRC B отвергает восстановленное значение ([FR1](REQUIREMENTS.md#fr1-повреждённые-данные-никогда-не-выдаются-за-верные)
выполняется), но [FR5](REQUIREMENTS.md#fr5-повреждённые-данные-восстанавливаются) и
[FR11](REQUIREMENTS.md#fr11-крах-не-оставляет-неверной-защиты) — нет. Тесты правила выше ловят это только на
минимальных пулах; на обычных между данными полосы и её чётностью не попадает ни одной синхронизации.

### Обратная запись раньше журнала

Нарушено правило [Бит до записи](#бит-до-записи): воркер отправляет обратную запись A, как только бит S установлен в
RAM, не дожидаясь записи журнала. Мутация [`writeback-before-log`](../../model/MUTATIONS), которая ломает LogCovers.

```mermaid
sequenceDiagram
    participant Up as Сверху
    participant W as Воркер
    participant Low as Нижнее устройство
    Up->>W: записать A1 поверх A0
    W->>Low: бит S установлен, журнал отправлен
    W->>Low: A1 отправлен сразу
    Note over W,Low: нарушено: журнала нет на устройстве
    Note over Low: крах: A1 остался, журнал потерян, S чистая
    W->>W: resume: S не помечена, пересчёта нет
    Note over Low: позже повреждён B
    Up->>W: прочитать B
    W->>Low: B восстановлен по A1 и P от A0
    Note over W: не проходит CRC B
    W-->>Up: EIO
```

Ущерб — тот же, что в контрдиаграмме [Очистка раньше чётности](#очистка-раньше-чётности): B потерян в пределах
избыточности. Нижнее устройство может завершать записи в любом порядке и сохранить при крахе любые из них, так что
запись A1 может пережить запись журнала, отправленную раньше неё.
