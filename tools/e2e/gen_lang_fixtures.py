"""產生 ja／es／ar／ms／yue／ko 測試會議 fixture (en_short 的翻譯版；12-02 Andrew「做日文、西班牙文、阿拉伯文、馬來文的測試會議」)。
人名、日期、數字、檢查點照 en_short；檢查點同時接受當地寫法與原文。執行：python tools/e2e/gen_lang_fixtures.py [語言…] (不給語言＝全部；會覆寫 audio 的 sha256／長度，合成後要重填) → tools/e2e/fixtures/meeting_<lang>_short.json
"""
import json
import os
import sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
SPK = ["A", "A", "B", "B", "B", "B", "C", "C", "C", "C", "C", "A", "A", "A", "A", "B", "B", "B", "B", "B", "B", "C", "C", "C", "C", "C"]

LANGS = {
    "ja": {
        "title": "Japanese test meeting (ja_short，en_short 的日文版)",
        "voices": {"A": "ja-JP-KeitaNeural", "B": "ja-JP-NanamiNeural", "C": "en-US-AvaMultilingualNeural"},
        "topic_keywords": ["研修", "安全", "ファームウェア", "注文"],
        "lines": [
            "それでは、今日の週次ミーティングを始めます。",
            "今日はいくつか議題があります。",
            "最初の議題は研修です。",
            "9月2日にプレゼンテーションスキルの研修があり、定員は30名です。",
            "これまでに22名が申し込んだので、残りは8名です。",
            "木曜日までにメアリーさんに名前を送ってください。",
            "2つ目の議題は安全についてです。",
            "先週、3階の生産ラインで小さな事故がありました。",
            "けが人はいませんでした。",
            "警告灯を8個設置しました。全員、8月15日までに安全の再教育を終えてください。",
            "担当はデビッドさんです。",
            "3つ目の議題は、電源装置のファームウェア更新です。",
            "報告されている問題はブルートゥースの切断です。",
            "修正版は3月15日にリリースする予定です。",
            "テストはケビンさんが担当し、少なくとも10回の回帰テストを行い、全面展開の前に100台で3日間動かします。",
            "4つ目の議題は顧客の注文です。",
            "ロータステックは2月28日までに電源装置のサンプルを200台ほしいそうです。",
            "価格が高すぎると考えていて、6パーセントの値引きを求めています。",
            "まず30台の試験注文を結んで、新しい見積もりを維持することを提案します。",
            "全員が賛成しました。",
            "ジョンさんが水曜日までにお客様に返事をします。",
            "では、まとめます。",
            "研修については、木曜日までにメアリーさんに名前を送ってください。",
            "ファームウェアについては、10回の回帰テストのあと3月15日に修正版をリリースすることに決まり、テストはケビンさんが担当します。",
            "顧客の注文については、新しい価格で30台の試験注文に合意し、ジョンさんが水曜日までにロータステックに返事をします。",
            "今日は以上です。皆さん、ありがとうございました。",
        ],
        "facts": {
            "T1訓練-日期": ["9月2日"], "T1訓練-名額": ["30名", "30人", "30"], "T1訓練-已報名": ["22"],
            "T1訓練-剩餘": ["8名", "8人"], "T1訓練-負責人": ["メアリー", "メアリ", "Mary"],
            "T2工安-警示燈": ["8個", "八個"], "T2工安-期限": ["8月15日"], "T2工安-負責人": ["デビッド", "デビット", "デイビッド", "David"],
            "T3韌體-上線": ["3月15日"], "T3韌體-輪數": ["10回"], "T3韌體-台數": ["100台"], "T3韌體-負責人": ["ケビン", "Kevin"],
            "T4訂單-客戶": ["ロータス", "Lotus"], "T4訂單-數量": ["200"], "T4訂單-日期": ["2月28日"],
            "T4訂單-折扣": ["6パーセント", "6%", "6％"], "T4訂單-試單": ["30台"], "T4訂單-負責人": ["ジョン", "John"], "T4訂單-回覆": ["水曜"],
        },
        "recap_facts": {"R訓練-負責人": ["メアリー", "Mary"], "R韌體-日期": ["3月15日"], "R韌體-負責人": ["ケビン", "Kevin"],
                        "R訂單-客戶": ["ロータス", "Lotus"], "R訂單-負責人": ["ジョン", "John"], "R訂單-期限": ["水曜", "Wednesday"]},
    },
    "es": {
        "title": "Spanish test meeting (es_short，en_short 的西班牙文版)",
        "voices": {"A": "es-ES-AlvaroNeural", "B": "es-ES-ElviraNeural", "C": "es-MX-DaliaNeural"},
        "topic_keywords": ["formación", "seguridad", "firmware", "pedido"],
        "lines": [
            "Bueno, empecemos la reunión semanal de hoy.",
            "Tenemos varios temas que tratar.",
            "El primer tema es la formación.",
            "Hay un curso de técnicas de presentación el 2 de septiembre, con 30 plazas.",
            "Ya se han inscrito 22 personas, así que quedan 8 plazas.",
            "Por favor, envíen sus nombres a Mary antes del jueves.",
            "El segundo tema es la seguridad.",
            "La semana pasada hubo un pequeño accidente en la línea de producción del tercer piso.",
            "Nadie resultó herido.",
            "Hemos instalado ocho luces de advertencia, y todos deben terminar el curso de repaso de seguridad antes del 15 de agosto.",
            "David es el responsable.",
            "El tercer tema es la actualización del firmware de la fuente de alimentación.",
            "El problema reportado es la desconexión del Bluetooth.",
            "La versión corregida está prevista para el 15 de marzo.",
            "Kevin organizará las pruebas, al menos diez rondas de pruebas de regresión, y la probaremos en 100 unidades durante tres días antes del despliegue completo.",
            "El cuarto tema es el pedido del cliente.",
            "Lotus Tech quiere 200 unidades de muestra de la fuente de alimentación antes del 28 de febrero.",
            "Creen que el precio es demasiado alto y piden un descuento del 6 por ciento.",
            "Propongo firmar primero un pedido de prueba de 30 unidades y mantener la nueva cotización.",
            "Todos están de acuerdo.",
            "John responderá al cliente antes del miércoles.",
            "Bueno, para terminar.",
            "Formación: los nombres van a Mary antes del jueves.",
            "Firmware: decidimos publicar la corrección el 15 de marzo después de diez rondas de pruebas de regresión, y Kevin se encarga de las pruebas.",
            "Pedido del cliente: acordamos un pedido de prueba de 30 unidades al nuevo precio, y John responderá a Lotus Tech antes del miércoles.",
            "Eso es todo por hoy, gracias a todos.",
        ],
        "facts": {
            "T1訓練-日期": ["2 de septiembre"], "T1訓練-名額": ["30 plazas", "30"], "T1訓練-已報名": ["22"],
            "T1訓練-剩餘": ["8 plazas", "ocho plazas", "8"], "T1訓練-負責人": ["Mary"],
            "T2工安-警示燈": ["ocho luces", "8 luces"], "T2工安-期限": ["15 de agosto"], "T2工安-負責人": ["David"],
            "T3韌體-上線": ["15 de marzo"], "T3韌體-輪數": ["diez rondas", "10 rondas"], "T3韌體-台數": ["100 unidades"], "T3韌體-負責人": ["Kevin"],
            "T4訂單-客戶": ["Lotus"], "T4訂單-數量": ["200"], "T4訂單-日期": ["28 de febrero"],
            "T4訂單-折扣": ["6 por ciento", "6%", "6 %"], "T4訂單-試單": ["30 unidades"], "T4訂單-負責人": ["John"], "T4訂單-回覆": ["miércoles"],
        },
        "recap_facts": {"R訓練-負責人": ["Mary"], "R韌體-日期": ["15 de marzo", "March 15"], "R韌體-負責人": ["Kevin"],
                        "R訂單-客戶": ["Lotus"], "R訂單-負責人": ["John"], "R訂單-期限": ["miércoles", "Wednesday"]},
    },
    "ar": {
        "title": "Arabic test meeting (ar_short，en_short 的阿拉伯文版)",
        "voices": {"A": "ar-SA-HamedNeural", "B": "ar-SA-ZariyahNeural", "C": "ar-EG-SalmaNeural"},
        "topic_keywords": ["التدريب", "السلامة", "البرنامج الثابت", "طلب"],
        "lines": [
            "حسنًا، لنبدأ اجتماعنا الأسبوعي اليوم.",
            "لدينا عدة مواضيع لمناقشتها.",
            "الموضوع الأول هو التدريب.",
            "هناك دورة في مهارات العرض يوم 2 سبتمبر، وعدد المقاعد 30 مقعدًا.",
            "سجّل حتى الآن 22 شخصًا، لذلك بقي 8 مقاعد.",
            "يرجى إرسال أسمائكم إلى ماري قبل يوم الخميس.",
            "الموضوع الثاني هو السلامة.",
            "في الأسبوع الماضي وقع حادث صغير في خط الإنتاج في الطابق الثالث.",
            "لم يُصب أحد.",
            "قمنا بتركيب ثمانية مصابيح تحذيرية، ويجب على الجميع إنهاء دورة تجديد السلامة قبل 15 أغسطس.",
            "ديفيد هو المسؤول عن ذلك.",
            "الموضوع الثالث هو تحديث البرنامج الثابت لمزوّد الطاقة.",
            "المشكلة المبلّغ عنها هي انقطاع اتصال البلوتوث.",
            "من المقرر إصدار النسخة المصححة في 15 مارس.",
            "سيتولى كيفن ترتيب الاختبارات، عشر جولات على الأقل من اختبارات الانحدار، وسنشغّلها على 100 وحدة لمدة ثلاثة أيام قبل الإطلاق الكامل.",
            "الموضوع الرابع هو طلب العميل.",
            "تريد شركة لوتس تك 200 وحدة عينة من مزوّد الطاقة قبل 28 فبراير.",
            "يرون أن السعر مرتفع جدًا ويطلبون خصمًا بنسبة 6 بالمئة.",
            "أقترح أن نوقّع أولًا طلبًا تجريبيًا من 30 وحدة ونحافظ على عرض السعر الجديد.",
            "وافق الجميع.",
            "سيرد جون على العميل قبل يوم الأربعاء.",
            "حسنًا، للتلخيص.",
            "التدريب: ترسل الأسماء إلى ماري قبل يوم الخميس.",
            "البرنامج الثابت: قررنا إصدار الإصلاح في 15 مارس بعد عشر جولات من اختبارات الانحدار، وكيفن مسؤول عن الاختبارات.",
            "طلب العميل: اتفقنا على طلب تجريبي من 30 وحدة بالسعر الجديد، وسيرد جون على لوتس تك قبل يوم الأربعاء.",
            "هذا كل شيء لليوم، شكرًا للجميع.",
        ],
        "facts": {
            "T1訓練-日期": ["2 سبتمبر", "٢ سبتمبر"], "T1訓練-名額": ["30", "٣٠"], "T1訓練-已報名": ["22", "٢٢"],
            "T1訓練-剩餘": ["8 مقاعد", "٨ مقاعد", "ثمانية مقاعد"], "T1訓練-負責人": ["ماري", "Mary"],
            "T2工安-警示燈": ["ثمانية مصابيح", "8 مصابيح", "٨ مصابيح"], "T2工安-期限": ["15 أغسطس", "١٥ أغسطس"], "T2工安-負責人": ["ديفيد", "David"],
            "T3韌體-上線": ["15 مارس", "١٥ مارس"], "T3韌體-輪數": ["عشر جولات", "10 جولات"], "T3韌體-台數": ["100 وحدة", "١٠٠ وحدة"],
            "T3韌體-負責人": ["كيفن", "Kevin"],
            "T4訂單-客戶": ["لوتس", "Lotus"], "T4訂單-數量": ["200", "٢٠٠"], "T4訂單-日期": ["28 فبراير", "٢٨ فبراير"],
            "T4訂單-折扣": ["6 بالمئة", "6%", "٦"], "T4訂單-試單": ["30 وحدة", "٣٠ وحدة"], "T4訂單-負責人": ["جون", "John"], "T4訂單-回覆": ["الأربعاء"],
        },
        "recap_facts": {"R訓練-負責人": ["ماري", "Mary"], "R韌體-日期": ["15 مارس", "March 15"], "R韌體-負責人": ["كيفن", "Kevin"],
                        "R訂單-客戶": ["لوتس", "Lotus"], "R訂單-負責人": ["جون", "John"], "R訂單-期限": ["الأربعاء", "Wednesday"]},
    },
    "ms": {
        "title": "Malay test meeting (ms_short，en_short 的馬來文版)",
        "voices": {"A": "ms-MY-OsmanNeural", "B": "ms-MY-YasminNeural", "C": "en-US-AvaMultilingualNeural"},
        "topic_keywords": ["latihan", "keselamatan", "perisian", "pesanan"],
        "lines": [
            "Baiklah, mari kita mulakan mesyuarat mingguan hari ini.",
            "Kita ada beberapa topik untuk dibincangkan.",
            "Topik pertama ialah latihan.",
            "Ada kursus kemahiran pembentangan pada 2 September, dengan 30 tempat.",
            "Setakat ini 22 orang telah mendaftar, jadi tinggal 8 tempat.",
            "Sila hantar nama anda kepada Mary sebelum hari Khamis.",
            "Topik kedua ialah keselamatan.",
            "Minggu lepas berlaku satu kemalangan kecil di barisan pengeluaran tingkat tiga.",
            "Tiada sesiapa yang cedera.",
            "Kami telah memasang lapan lampu amaran, dan semua orang mesti menamatkan latihan ulang kaji keselamatan sebelum 15 Ogos.",
            "David bertanggungjawab untuk perkara itu.",
            "Topik ketiga ialah kemas kini perisian tegar bekalan kuasa.",
            "Masalah yang dilaporkan ialah sambungan Bluetooth terputus.",
            "Versi yang dibaiki dijangka dilancarkan pada 15 Mac.",
            "Kevin akan mengatur ujian, sekurang-kurangnya sepuluh pusingan ujian regresi, dan kami akan menjalankannya pada 100 unit selama tiga hari sebelum pelancaran penuh.",
            "Topik keempat ialah pesanan pelanggan.",
            "Lotus Tech mahu 200 unit sampel bekalan kuasa sebelum 28 Februari.",
            "Mereka rasa harganya terlalu tinggi dan meminta diskaun 6 peratus.",
            "Saya cadangkan kita tandatangani pesanan percubaan 30 unit dahulu dan kekalkan sebut harga baharu.",
            "Semua orang bersetuju.",
            "John akan membalas kepada pelanggan sebelum hari Rabu.",
            "Baiklah, sebagai rumusan.",
            "Latihan: nama dihantar kepada Mary sebelum hari Khamis.",
            "Perisian tegar: kami memutuskan untuk melancarkan pembaikan pada 15 Mac selepas sepuluh pusingan ujian regresi, dan Kevin bertanggungjawab atas ujian.",
            "Pesanan pelanggan: kami bersetuju dengan pesanan percubaan 30 unit pada harga baharu, dan John akan membalas kepada Lotus Tech sebelum hari Rabu.",
            "Itu sahaja untuk hari ini, terima kasih semua.",
        ],
        "facts": {
            "T1訓練-日期": ["2 September"], "T1訓練-名額": ["30 tempat", "30"], "T1訓練-已報名": ["22"],
            "T1訓練-剩餘": ["8 tempat", "lapan tempat", "8"], "T1訓練-負責人": ["Mary"],
            "T2工安-警示燈": ["lapan lampu", "8 lampu"], "T2工安-期限": ["15 Ogos"], "T2工安-負責人": ["David"],
            "T3韌體-上線": ["15 Mac"], "T3韌體-輪數": ["sepuluh pusingan", "10 pusingan"], "T3韌體-台數": ["100 unit"], "T3韌體-負責人": ["Kevin"],
            "T4訂單-客戶": ["Lotus"], "T4訂單-數量": ["200"], "T4訂單-日期": ["28 Februari"],
            "T4訂單-折扣": ["6 peratus", "6%"], "T4訂單-試單": ["30 unit"], "T4訂單-負責人": ["John"], "T4訂單-回覆": ["Rabu"],
        },
        "recap_facts": {"R訓練-負責人": ["Mary"], "R韌體-日期": ["15 Mac", "March 15"], "R韌體-負責人": ["Kevin"],
                        "R訂單-客戶": ["Lotus"], "R訂單-負責人": ["John"], "R訂單-期限": ["Rabu", "Wednesday"]},
    },
    "yue": {
        "title": "Cantonese test meeting (yue_short，en_short 的粵語版)",
        # 只有兩個聲線：A 和 C 同聲 (聲音相同的 A、C 只在第 11→12 句相鄰)
        "voices": {"A": "zh-HK-HiuMaanNeural", "B": "zh-HK-WanLungNeural", "C": "zh-HK-HiuMaanNeural"},
        "topic_keywords": ["培訓", "安全", "韌體", "訂單"],
        "lines": [
            "好，我哋開始今日嘅每週會議。",
            "今日有幾個議題要講。",
            "第一個議題係培訓。",
            "9月2號有一個簡報技巧課程，名額有30個。",
            "到而家已經有22個人報名，所以仲剩返8個名額。",
            "請喺星期四之前將你哋嘅名交畀Mary。",
            "第二個議題係安全。",
            "上星期，喺三樓嘅生產線有一宗小意外。",
            "冇人受傷。",
            "我哋已經裝咗8盞警告燈，所有人一定要喺8月15號之前完成安全重溫課程。",
            "呢件事由David負責。",
            "第三個議題係電源供應器嘅韌體更新。",
            "收到嘅問題係藍牙會斷線。",
            "修正版預計喺3月15號推出。",
            "Kevin會安排測試，最少要做10輪回歸測試，全面推出之前，我哋會喺100部機上面試行3日。",
            "第四個議題係客戶訂單。",
            "Lotus Tech想喺2月28號之前攞到200部電源供應器樣品。",
            "佢哋覺得價錢太貴，要求6%嘅折扣。",
            "我建議先簽一張30部嘅試用訂單，同時維持新嘅報價。",
            "大家都同意。",
            "John會喺星期三之前回覆客戶。",
            "好，總結一下。",
            "培訓方面，星期四之前將名交畀Mary。",
            "韌體方面，我哋決定做完10輪回歸測試之後，喺3月15號推出修正版，測試由Kevin負責。",
            "客戶訂單方面，我哋同意以新價錢落30部嘅試用訂單，John會喺星期三之前回覆Lotus Tech。",
            "今日就係咁多，多謝大家。",
        ],
        "facts": {
            "T1訓練-日期": ["9月2號", "9月2日"], "T1訓練-名額": ["30個", "30"], "T1訓練-已報名": ["22"],
            "T1訓練-剩餘": ["8個名額", "8個位"], "T1訓練-負責人": ["Mary", "瑪麗"],
            "T2工安-警示燈": ["8盞", "八盞", "8個警告燈"], "T2工安-期限": ["8月15號", "8月15日"], "T2工安-負責人": ["David", "大衛"],
            "T3韌體-上線": ["3月15號", "3月15日"], "T3韌體-輪數": ["10輪", "十輪"], "T3韌體-台數": ["100部", "100台", "一百部"],
            "T3韌體-負責人": ["Kevin", "凱文"],
            "T4訂單-客戶": ["Lotus"], "T4訂單-數量": ["200"], "T4訂單-日期": ["2月28號", "2月28日"],
            "T4訂單-折扣": ["6%", "百分之六", "百分之6"], "T4訂單-試單": ["30部", "三十部"], "T4訂單-負責人": ["John", "約翰"],
            "T4訂單-回覆": ["星期三", "禮拜三", "週三"],
        },
        "recap_facts": {"R訓練-負責人": ["Mary"], "R韌體-日期": ["3月15號", "3月15日"], "R韌體-負責人": ["Kevin"],
                        "R訂單-客戶": ["Lotus"], "R訂單-負責人": ["John"], "R訂單-期限": ["星期三", "禮拜三"]},
    },
    "ko": {
        "title": "Korean test meeting (ko_short，en_short 的韓文版)",
        "voices": {"A": "ko-KR-InJoonNeural", "B": "ko-KR-SunHiNeural", "C": "ko-KR-InJoonNeural"},      # 只有兩個聲線，同 yue
        "topic_keywords": ["교육", "안전", "펌웨어", "주문"],
        "lines": [
            "네, 그럼 오늘 주간 회의를 시작하겠습니다.",
            "오늘은 논의할 안건이 몇 가지 있습니다.",
            "첫 번째 안건은 교육입니다.",
            "9월 2일에 프레젠테이션 기술 교육이 있고, 정원은 30명입니다.",
            "지금까지 22명이 신청해서 8자리가 남았습니다.",
            "목요일까지 메리 씨에게 이름을 보내 주세요.",
            "두 번째 안건은 안전입니다.",
            "지난주에 3층 생산 라인에서 작은 사고가 있었습니다.",
            "다친 사람은 없었습니다.",
            "경고등을 8개 설치했고, 모두 8월 15일까지 안전 재교육을 마쳐야 합니다.",
            "담당자는 데이비드 씨입니다.",
            "세 번째 안건은 전원 공급 장치의 펌웨어 업데이트입니다.",
            "보고된 문제는 블루투스 연결 끊김입니다.",
            "수정 버전은 3월 15일에 출시할 예정입니다.",
            "케빈 씨가 테스트를 준비해서 회귀 테스트를 최소 10회 진행하고, 전면 배포 전에 100대에서 3일 동안 돌려 보겠습니다.",
            "네 번째 안건은 고객 주문입니다.",
            "로터스 테크는 2월 28일까지 전원 공급 장치 샘플 200대를 원합니다.",
            "가격이 너무 비싸다고 하면서 6퍼센트 할인을 요청했습니다.",
            "먼저 30대 시험 주문을 체결하고 새 견적은 그대로 유지할 것을 제안합니다.",
            "모두 동의했습니다.",
            "존 씨가 수요일까지 고객에게 답변할 것입니다.",
            "그럼 정리하겠습니다.",
            "교육은 목요일까지 메리 씨에게 이름을 보내 주세요.",
            "펌웨어는 회귀 테스트를 10회 진행한 뒤 3월 15일에 수정 버전을 출시하기로 했고, 테스트는 케빈 씨가 담당합니다.",
            "고객 주문은 새 가격으로 30대 시험 주문을 하기로 합의했고, 존 씨가 수요일까지 로터스 테크에 답변할 것입니다.",
            "오늘은 여기까지입니다. 모두 감사합니다.",
        ],
        "facts": {
            "T1訓練-日期": ["9월 2일", "구월 이일"], "T1訓練-名額": ["30명", "서른 명", "삼십 명"], "T1訓練-已報名": ["22", "스물두 명", "이십이 명"],
            "T1訓練-剩餘": ["8자리", "여덟 자리"], "T1訓練-負責人": ["메리", "Mary"],
            "T2工安-警示燈": ["8개", "여덟 개"], "T2工安-期限": ["8월 15일", "팔월 십오일"], "T2工安-負責人": ["데이비드", "데이빗", "David"],
            "T3韌體-上線": ["3월 15일", "삼월 십오일"], "T3韌體-輪數": ["10회", "십 회"], "T3韌體-台數": ["100대", "백 대"], "T3韌體-負責人": ["케빈", "Kevin"],
            "T4訂單-客戶": ["로터스", "Lotus"], "T4訂單-數量": ["200", "이백 대"], "T4訂單-日期": ["2월 28일", "이월 이십팔일"],
            "T4訂單-折扣": ["6퍼센트", "6%", "육 퍼센트", "6프로"], "T4訂單-試單": ["30대", "서른 대", "삼십 대"], "T4訂單-負責人": ["존 씨", "John"],
            "T4訂單-回覆": ["수요일"],
        },
        "recap_facts": {"R訓練-負責人": ["메리"], "R韌體-日期": ["3월 15일"], "R韌體-負責人": ["케빈"],
                        "R訂單-客戶": ["로터스"], "R訂單-負責人": ["존 씨"], "R訂單-期限": ["수요일"]},
    },
}

# 紀要不一定用會議的語言寫 (12-02：fr／es／ms 的紀要是英文、ja／ar 是中文)：recap 檢查點另收英文與中文紀要的寫法
RECAP_ANY = {"R訓練-負責人": ["Mary", "Marie", "瑪麗", "瑪莉", "麥莉", "メアリー", "ماري"],
             "R韌體-日期": ["March 15", "15 March", "15 Mar", "Mar 15", "3月15日", "3/15", "15 mars", "15 de marzo", "15 Mac", "15 مارس", "١٥ مارس"],
             "R韌體-負責人": ["Kevin", "凱文", "ケビン", "كيفن"],
             "R訂單-客戶": ["Lotus", "蓮花", "ロータス", "لوتس"],
             "R訂單-負責人": ["John", "約翰", "ジョン", "جون"],
             "R訂單-期限": ["Wednesday", "Wed", "週三", "星期三", "水曜", "mercredi", "miércoles", "Rabu", "الأربعاء"]}

# 議題關鍵字的其他寫法 (和 topic_keywords 同順序)：外語會議的紀要是英文 (es／fr／ms／ar) 或中文 (ja)，只比原文關鍵字時
# es_short 的英文紀要議題覆蓋率永遠 0.25 (12-04 smoke：只有 firmware 同形)
TOPIC_ANY = [["training", "訓練", "研修"], ["safety", "security", "安全", "公安"], ["firmware", "韌體"], ["order", "訂單"]]


def build(lang):
    d = LANGS[lang]
    assert len(d["lines"]) == len(SPK), lang
    for k, vs in RECAP_ANY.items():
        d["recap_facts"][k] = d["recap_facts"].get(k, []) + [v for v in vs if v not in d["recap_facts"].get(k, [])]
    return {"schema": 1, "title": d["title"], "minutes": 2.3, "lang": lang, "facts": d["facts"], "recap_facts": d["recap_facts"],
            "topic_keywords": d["topic_keywords"], "topic_keywords_alt": TOPIC_ANY, "n_topics": 4, "voices": d["voices"],
            "lines": [[s, t] for s, t in zip(SPK, d["lines"])],
            "audio": {"file": f"meeting_{lang}_short.wav", "sr": 16000, "tts": "edge-tts", "gen": "tools/e2e/gen_lang_audio.py"}}


def main(argv=None):
    langs = sys.argv[1:] if argv is None else argv
    unknown = [x for x in langs if x not in LANGS]
    if unknown:
        raise SystemExit(f"沒有這個語言：{' '.join(unknown)} (有 {' '.join(LANGS)})")
    for lang in langs or LANGS:
        path = os.path.join(OUT, f"meeting_{lang}_short.json")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(build(lang), f, ensure_ascii=False, indent=1)
            f.write("\n")
        print("wrote", path)


if __name__ == "__main__":
    main()
