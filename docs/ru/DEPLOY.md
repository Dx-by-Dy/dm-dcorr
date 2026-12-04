# VM для разработки

Никогда не загружайте драйвер и не запускайте его тесты на хосте: они перезаписывают `/dev/vdb`, а ошибка в драйвере
может уронить ядро. Всё работает в VM на QEMU, которой управляет `deploy/vm.sh`. В ней последняя Fedora с
отладочным ядром (KASAN, lockdep, UBSAN, kmemleak), доступная по SSH на localhost.

```bash
deploy/vm.sh create       # once: download the image, create and provision the VM
deploy/vm.sh start        # start the VM and wait for SSH
deploy/vm.sh reinit       # sync the working tree, rebuild the driver and dcorrsetup, reload, recreate the device
deploy/vm.sh test [ARGS]  # reinit, run the tests, ARGS go to pytest: -m "not slow", -k corruption
deploy/vm.sh test -s      # the same on the smallest pools (src/pools.h); reinit -s builds them too
deploy/vm.sh run [ARGS]   # pytest ARGS on the driver as loaded, with no sync nor reinit
deploy/vm.sh check        # compiler warnings at W=1, sparse, context analysis of Clang, checkpatch; dcorrsetup with -Werror
deploy/vm.sh ssh [CMD]    # shell in the VM or run CMD there
deploy/vm.sh status       # the VM, the test disk and the driver
deploy/vm.sh reset        # power off and start again, for a stuck kernel
deploy/vm.sh stop
```

Драйвер разрабатывается, собирается и проверяется только в VM. На хосте `make check` останавливается с ошибкой, так
как он оставил бы объектные файлы в дереве и проверял бы без sparse из VM; обычный `make` оставлен для
пользователей.

Хосту нужны KVM (`/dev/kvm`, доступный его пользователю на запись), QEMU (`qemu-system-x86_64`, `qemu-img`),
`xorriso`, `curl`, `rsync`, `ssh-keygen` и Python 3; `create` сначала проверяет их.

`deploy/vm.sh help` перечисляет все команды и настройки, которые задаются переменными окружения.

## Где что лежит

- VM живёт вне репозитория, в `~/vms/corrdm` (`CORRDM_VM_DIR`). Журналы тестов там же в `logs/`, консоль ядра в
  `serial.log`, консоль предыдущей загрузки в `serial.prev.log`.
- Рабочее дерево копируется в `~/corrdm` в VM, вместе с незакоммиченными изменениями. Правьте на хосте, а не в VM:
  следующая синхронизация перезапишет копию.
- Тесты описаны в [TESTS.md](TESTS.md).

## Тестовый диск

Гость видит его как `/dev/vdb`. Полный прогон тестов пишет на него больше сотни гигабайт, в основном `fio` по одним
и тем же небольшим областям, поэтому по умолчанию это файл в 2 GiB в RAM, `/dev/shm/corrdm/vdb.img`. Тесты
используют только его первые 512 MiB. На нём нет ничего ценного: `deploy/vm.sh start` создаёт его заново, если его
нет, например после перезагрузки хоста.

Чтобы тестировать на настоящем диске, укажите в `CORRDM_TEST_DISK_DIR` каталог на нём, для каждой команды сеанса:

```bash
export CORRDM_TEST_DISK_DIR=~/vms/corrdm
deploy/vm.sh stop && deploy/vm.sh start
```

QEMU открывает его с `cache=none`, так что гость в любом случае видит диск с кэшем обратной записи, и flush доходит
до файла. На настоящем диске он использует Linux AIO, а на tmpfs, где Linux AIO блокируется, — свои потоки.

## Код

`deploy/vm.sh` читает настройки и запускает команду из `deploy/vm/`:

| Файл | Что делает |
| ---- | ---------- |
| `config.sh` | Настройки и их значения по умолчанию, `log` и `die` |
| `connection.sh` | Работает ли VM, SSH, `guest_run` |
| `image.sh` | `create`, `provision`, `destroy` |
| `power.sh` | `start`, `stop`, `reset`, `status`, тестовый диск |
| `driver.sh` | `sync`, `reinit`, `test`, `check` |
| `guest.sh` | Работает от root внутри VM: пересобирает и перезагружает драйвер и `dcorrsetup`, форматирует `/dev/vdb` и создаёт на нём `dcorr`, проверяет журнал ядра на отчёты, запускает pytest |

`guest_run` передаёт `guest.sh` по SSH в `bash` внутри VM, так что гостю нужно только синхронизированное дерево.
`guest.sh` отказывается работать вне VM.

## sparse

`deploy/vm.sh check` запускает `sparse` через сборку ядра (`C=1`). Ядро принимает его, только если он понимает
`__typeof_unqual__`, а sparse 0.6.4 из Fedora не понимает, так что без более нового `make check` печатает
предупреждение и продолжает без него. Соберите его из upstream внутри VM, один раз; `/usr/local/bin` стоит первым в
`secure_path` у `sudo`, так что `make check` его находит:

```bash
deploy/vm.sh ssh 'sudo dnf -y -q install git && git clone --depth 1 https://git.kernel.org/pub/scm/devel/sparse/sparse.git ~/sparse && make -C ~/sparse -j6 sparse && sudo install -m 755 ~/sparse/sparse /usr/local/bin/sparse'
deploy/vm.sh ssh 'sh /usr/src/kernels/$(uname -r)/scripts/checker-valid.sh sparse -m64 -mlittle-endian'   # must print 1
```

Проверено с коммитом `84ec065` от 2026-10-22, у которого `--version` всё ещё говорит 0.6.4. Намеренная ошибка
порядка байт (`md->crc[i] = current_crc` без `cpu_to_le64`) даёт `incorrect type in assignment`.

## Context analysis

`deploy/vm.sh check` также запускает context analysis Clang (D36), `tools/context-analysis.py`, после сборки GCC. Ядро
Fedora собрано GCC и без `CONFIG_WARN_CONTEXT_ANALYSIS`, а kbuild не может собрать модуль Clang поверх него, так как
передаёт флаги, которые знает только GCC. Поэтому инструмент берёт команду каждого объекта из его файла `.cmd`,
оставляет пути include, define и опции цели и запускает Clang на исходнике с `-fsyntax-only` и флагами
`scripts/Makefile.context-analysis`, среди них подавления ядра для его заголовков. Clang ничего не собирает, так что
ничего из того, что он мог бы собрать, не загружается. Любое предупреждение проваливает проверку.

`provision` ставит `clang`; на VM, подготовленной раньше, поставьте его один раз:

```bash
deploy/vm.sh ssh 'sudo dnf -y -q install clang'
```

Проверено с Clang 23.1.6 из Fedora 45 и ядром 7.2.15. Аннотации описаны в
[ARCHITECTURE.md](ARCHITECTURE.md#синхронизация), намеренные поломки, которые он ловит, — в
[TESTS.md](TESTS.md#ловят-ли-тесты-ошибки).

## Минимальные пулы

`deploy/vm.sh test -s` и `reinit -s` собирают драйвер с `DCORR_SMALL_POOLS` (`make small` в VM): 8 элементов кэша,
1 задание, 1 чанк для согласования, 2 области метаданных, 2 чтения и задания в полёте (D36). Тогда каждое ожидание
пула достигается в обычных тестах, так что deadlock, которому нужен пустой пул, проявляется как зависание (код
выхода 3). Драйвер отдаёт размеры как параметры только для чтения в `/sys/module/dm_dcorr/parameters/`, а тесты,
которым нужны обычные, пропускаются, см. [TESTS.md](TESTS.md#как-работает-тест). Запускайте его с каждым шагом,
который меняет ожидания или пулы, и с каждым полным прогоном.

## Тесты и зависания

- Тест также падает на отчётах `BUG`, `WARNING`, KASAN, UBSAN, lockdep и о зависших задачах в журнале ядра, а
  прогон — на таком отчёте, пока `deploy/vm.sh test` создаёт устройство, или если lockdep выключился за прогон.
- Зависание сразу завершает прогон с кодом выхода 3 и оставляет VM зависшей для изучения. Заблокированные задачи и
  занятые workqueue есть в журнале ядра, сохранённом в `logs/`. Затем выполните `deploy/vm.sh reset`.
- Перед прогоном, который должен показать, что lockdep был включён всё время, начните с чистой загрузки через
  `deploy/vm.sh reset`: после прогона `sudo grep debug_locks /proc/lockdep_stats` должен дать 1. Lockdep
  выключается сам после первого отчёта.
- У VM нет видеокарты (`-vga none`): гонка в драйвере DRM видеокарты по умолчанию однажды дала отчёт KASAN при
  загрузке, а он выключает lockdep. Консоль — последовательный порт, `serial.log`.
- Не снимайте цифры бенчмарков на отладочном ядре: его проверки определяют время.

## Ферма

`deploy/farm.py` запускает тесты на ферме: копиях VM для разработки на этом хосте и на других по SSH, каждой из
которых управляет `deploy/vm.sh` со своим каталогом, портом и тестовым диском. Он отдаёт по одному тесту следующей
свободной VM, так что прогон на обоих пулах занимает примерно время всех его тестов, делённое на число VM. Ферма лежит
в `~/vms/corrdm-farm` на каждом хосте (`CORRDM_FARM_DIR` на этом).

```bash
deploy/farm.py setup                    # copy the image of the development VM to every host, again after a provision
deploy/farm.py run                      # every test on both pools
deploy/farm.py run -m "not slow"        # the fast ones on both pools
deploy/farm.py run -p smallest test_parity.py
deploy/farm.py run --failed             # again what did not pass in the last run
deploy/farm.py stop                     # shut every VM of the farm down
```

- Хосты перечислены в `farm.hosts` в корне репозитория (`CORRDM_FARM_HOSTS`), который git игнорирует, так как в нём
  адреса и ключи этой машины, по строке на каждый: `local` или адрес SSH,
  число VM, их CPU и память, затем опции SSH:

  ```text
  local 3 4 6G
  user@host 3 4 6G -i ~/.ssh/key
  ```

  VM берёт свою память и тестовый диск в 2 GiB, в `/dev/shm`, из RAM своего хоста, и её CPU лучше не превышать
  числом CPU хоста. Каждому хосту нужны KVM, QEMU и `rsync`; к удалённому подключаются по SSH с ключом и без запросов
  (ферма запускает SSH в пакетном режиме), и больше там ничего не ставится. `setup` сводит в один файл
  `~/vms/corrdm/root.qcow2` (сначала остановите ту VM), копирует его на каждый хост и делает поверх него оверлей для
  каждой VM. Пользователь гостя остаётся пользователем этого хоста (`CORRDM_GUEST_USER`). Запускайте `setup` снова
  после каждого изменения той VM, как `deploy/vm.sh provision` или установка в неё инструмента: ферма запускает то,
  что лежит в её образе.
- Прогон сначала копирует рабочее дерево в `tree/` фермы на каждом хосте, так что изменения на хосте за это время в
  него не попадают. Каждая VM загружается заново, получает дерево и собирает драйвер для обычных или минимальных
  пулов; VM, для пулов которой тестов не осталось, пересобирает его для других.
- Тест, который шёл 30 секунд или дольше, запускается в отдельной сессии pytest через `deploy/vm.sh run`; более
  короткие тесты одного файла делят сессию, до 30 секунд в сумме, что экономит секунду и больше на каждом. Первыми идут
  самые долгие сессии, по времени тестов в `durations.json` фермы; тест, который ещё не запускался, идёт один и рано.
  Опция `--farm-report` в `tests/conftest.py` очищает журнал ядра в начале сессии, отмечает в нём начало каждого теста
  и пишет отчёт о каждой фазе каждого теста, так что у каждого теста свой исход, время, вывод и журнал ядра. После
  зависания тесты сессии, которые так и не начались, возвращаются в очередь.
- Зависание, тест дольше 15 минут или VM, до которой больше не достучаться, перезагружают эту VM, как и падение, после
  которого lockdep выключен; прогон идёт дальше. Сессия, от которой отказывается `tests/conftest.py`, как при
  lockdep, выключенном отчётом раньше в этой загрузке, возвращается в очередь после перезагрузки; VM, которая
  отказывает дважды подряд, выходит из прогона.
- Журналы лежат в `runs/DATE-TIME/` фермы, последний прогон в `runs/latest`: `results.jsonl` со строкой на тест
  (пулы, VM, исход, секунды, журнал), `logs/POOLS/` с выводом pytest и журналом ядра каждого теста и концом
  `serial.log` после зависания, `vms/` с тем, что делала каждая VM, и `summary.txt` со счётчиками, тем, что не
  прошло, самыми медленными тестами и состоянием lockdep в конце на каждой VM.
- В конце VM выключаются (`--keep` оставляет их работать). Код выхода 0, когда каждый тест прошёл или пропущен.

## Намеренная поломка драйвера

Чтобы проверить, что тесты ловят ошибку, сломайте копию в VM и протестируйте её без синхронизации:

```bash
deploy/vm.sh sync
deploy/vm.sh ssh                       # edit ~/corrdm/src/ in the VM
deploy/vm.sh test --no-sync -m "not slow"
deploy/vm.sh sync                      # restore the copy
```

Результаты на сегодня — в последнем разделе [TESTS.md](TESTS.md#ловят-ли-тесты-ошибки).

## Проверка документации

Документы лежат в `docs/en/`, а на русском — в `docs/ru/`. Перед коммитом запустите на хосте:

```bash
tools/check-docs.py              # links and anchors, tests named, pairs of languages, mermaid diagrams
tools/check-docs.py --no-mermaid # without the mermaid CLI, which npx fetches on its first run
```

Нужны Python 3 и, для диаграмм, Node.js с `npx`. Что документы говорят то же, что код и друг друга, проверяется
вручную.

## Проверка модели

У протокола чётности и журнала есть модель на TLA+, `model/Parity.tla`, которую TLC проверяет до того, как написан код
протокола ([D37](DECISIONS.md#d37-протокол-чётности-и-журнала)). TLC запускается на хосте: это проверщик моделей на
Java, а не драйвер. `tools/tlc.py` скачивает его один раз, закреплённой версии, проверенной по SHA-256, в
`~/.cache/dcorr-tla`, и запускает каждую проверку во временном каталоге там же, так как его состояния занимают
гигабайты, а `/tmp` может быть в RAM. Нужна Java 11 или новее.

```bash
tools/tlc.py                              # every configuration in model/
tools/tlc.py M1.cfg                       # one of them
tools/tlc.py --mutations                  # TLC must fail on each mutation of model/MUTATIONS
tools/tlc.py --mutations two-log-writes   # one of them
```

`Sim.cfg` не проверяется целиком, а симулируется: TLC проходит случайные поведения от начала и проверяет каждое, по
умолчанию 200 000 длиной до 300 шагов (`--traces`, `--depth`). Симуляция ничего не доказывает, а лишь не находит
ошибки в пройденном; зато она достаёт до размеров, недоступных полной проверке, и нашла дыру, которую другие не нашли
(D37).

Результаты 2026-12-03 на 12 ядрах:

| Конфигурация | Что | Различных состояний | Время |
| ------------ | --- | ------------------- | ----- |
| `M1.cfg` | одна полоса 2 + 1, два нижних запроса в полёте | 4 334 106 | 15 с |
| `M2.cfg` | одна полоса 2 + 2 | 106 171 172 | 6,5 мин |
| `S2.cfg` | две полосы 2 + 1, пул из одного элемента чётности, элементов данных меньше, чем слотов данных | 25 192 564 | 2 мин |
| `Faults.cfg` | `M1.cfg` с двумя крахами и двумя сбоями | 33 760 706 | 2 мин |
| `Live.cfg` | живость `M1.cfg` | 8 667 527 | 8 мин |
| `Sim.cfg` | три полосы 3 + 2, три нижних запроса в полёте, симуляция | 200 004 поведения | 12 мин |

Каждая из 11 мутаций `model/MUTATIONS` даёт ожидаемое нарушение, каждая за несколько секунд, кроме
`recompute-again`, которой нужна проверка живости, 1,5 мин.

Изменение протокола сначала меняет модель, затем D37, затем код; новое правило получает мутацию в `model/MUTATIONS`,
которая его ломает, и TLC должен её найти.
