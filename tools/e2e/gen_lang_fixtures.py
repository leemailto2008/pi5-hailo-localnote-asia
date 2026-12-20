"""產生 ja／es／ar／ms／yue／ko／zh 測試會議 fixture (en_short 的翻譯版；12-02 Andrew「做日文、西班牙文、阿拉伯文、馬來文的測試會議」)。
人名、日期、數字、檢查點照 en_short；檢查點同時接受當地寫法與原文。執行：python tools/e2e/gen_lang_fixtures.py [語言…] (不給語言＝全部；會覆寫 audio 的 sha256／長度，合成後要重填) → tools/e2e/fixtures/meeting_<lang>_short.json
"""
import json
import os
import sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
SPK = ["A", "A", "B", "B", "B", "B", "C", "C", "C", "C", "C", "A", "A", "A", "A", "B", "B", "B", "B", "B", "B", "C", "C", "C", "C", "C"]

LANGS = {
    "zh": {     # P166：外語→中文翻譯的參考稿 (translate_score.py)。數字寫法照 meeting_3min 的中文測資 (國字)；檢查點國字、阿拉伯數字都收
        "title": "Chinese test meeting (zh_short，en_short 的中文版)",
        "voices": {"A": "zh-TW-HsiaoChenNeural", "B": "zh-TW-YunJheNeural", "C": "zh-TW-HsiaoYuNeural"},
        "topic_keywords": ["訓練", "工安", "韌體", "訂單"],
        "lines": [
            "好，我們開始今天的週會。",
            "今天有幾個議題要討論。",
            "第一個議題是訓練。",
            "九月二日有一堂簡報技巧課程，名額有三十個。",
            "目前已經有二十二個人報名，所以還剩八個名額。",
            "請在週四前把名單交給Mary。",
            "第二個議題是工安。",
            "上週三樓產線發生一起小事故。",
            "沒有人受傷。",
            "我們已經加裝八支警示燈，所有人都要在八月十五日前完成工安複訓。",
            "這件事由David負責。",
            "第三個議題是電源供應器的韌體更新。",
            "目前回報的問題是藍牙斷線。",
            "修正版預計三月十五日上線。",
            "Kevin會安排測試，至少要做十輪回歸測試，全面更新前先在一百台設備上試跑三天。",
            "第四個議題是客戶訂單。",
            "Lotus Tech希望在二月二十八日前拿到兩百台電源供應器樣品。",
            "他們覺得價格太高，希望降價百分之六。",
            "我建議先簽三十台的試單，價格維持新報價。",
            "大家都同意。",
            "John會在週三前回覆客戶。",
            "好，最後總結一下。",
            "訓練方面，週四前把名單交給Mary。",
            "韌體方面，決議是做完十輪回歸測試後，在三月十五日推出修正版，測試由Kevin負責。",
            "客戶訂單方面，決議是以新價格簽三十台的試單，John會在週三前回覆Lotus Tech。",
            "今天就到這裡，謝謝大家。",
        ],
        "facts": {
            "T1訓練-日期": ["9月2", "九月二", "9/2"], "T1訓練-名額": ["30個", "三十個", "30名", "三十名", "30位", "三十位", "30人", "三十人", "30席", "三十席"],
            "T1訓練-已報名": ["22", "二十二"],
            "T1訓練-剩餘": ["8個名額", "八個名額", "8個位", "八個位", "8個座位", "八個座位", "8個空位", "八個空位", "8個席位", "八個席位", "8個空缺", "八個空缺", "8席", "八席", "8名", "八名"],
            "T1訓練-負責人": ["Mary", "瑪麗", "瑪莉"],
            "T2工安-警示燈": ["8支", "八支", "8個警", "八個警", "8盞", "八盞", "8組警", "八組警"], "T2工安-期限": ["8月15", "八月十五", "8/15"],
            "T2工安-負責人": ["David", "大衛"],
            "T3韌體-上線": ["3月15", "三月十五", "3/15"], "T3韌體-輪數": ["10輪", "十輪", "10次", "十次", "10回", "十回"],
            "T3韌體-台數": ["100台", "一百台", "100個", "一百個", "100部", "一百部", "100套", "一百套", "100單位", "一百單位"],
            "T3韌體-負責人": ["Kevin", "凱文"],
            "T4訂單-客戶": ["Lotus", "蓮花"], "T4訂單-數量": ["200", "兩百", "二百"], "T4訂單-日期": ["2月28", "二月二十八", "2/28"],
            "T4訂單-折扣": ["6%", "百分之六", "百分之6"], "T4訂單-試單": ["30台", "三十台", "30個", "三十個", "30部", "三十部", "30套", "三十套", "30件", "三十件", "30單位", "三十單位"],
            "T4訂單-負責人": ["John", "約翰"], "T4訂單-回覆": ["週三", "星期三", "禮拜三", "周三"],
        },
        "recap_facts": {"R訓練-負責人": ["Mary", "瑪麗"], "R韌體-日期": ["3月15", "三月十五"], "R韌體-負責人": ["Kevin", "凱文"],
                        "R訂單-客戶": ["Lotus", "蓮花"], "R訂單-負責人": ["John", "約翰"], "R訂單-期限": ["週三", "星期三"]},
    },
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
# 12-20：Mary 補「Maria／瑪麗亞／梅麗亞／瑪利亞」(阿拉伯文 ماري 音譯；外語會議中文紀要 31 份有 7 份這樣寫、原本算漏)
RECAP_ANY = {"R訓練-負責人": ["Mary", "Marie", "瑪麗", "瑪莉", "麥莉", "メアリー", "ماري", "Maria", "瑪麗亞", "梅麗亞", "瑪利亞"],
             "R韌體-日期": ["March 15", "15 March", "15 Mar", "Mar 15", "3月15日", "3/15", "15 mars", "15 de marzo", "15 Mac", "15 مارس", "١٥ مارس"],
             "R韌體-負責人": ["Kevin", "凱文", "ケビン", "كيفن"],
             "R訂單-客戶": ["Lotus", "蓮花", "ロータス", "لوتس"],
             "R訂單-負責人": ["John", "約翰", "ジョン", "جون"],
             "R訂單-期限": ["Wednesday", "Wed", "週三", "星期三", "水曜", "mercredi", "miércoles", "Rabu", "الأربعاء"]}

# 議題關鍵字的其他寫法 (和 topic_keywords 同順序)：外語會議的紀要是英文 (es／fr／ms／ar) 或中文 (ja)，只比原文關鍵字時
# es_short 的英文紀要議題覆蓋率永遠 0.25 (12-04 smoke：只有 firmware 同形)
# 12-20：韌體議題補「程式更新／軟體更新／固件」——阿拉伯文會議的中文紀要 10 份有 8 份寫「程式更新」沒寫「韌體」，議題覆蓋率一直少算 0.25
# 訓練補「培訓／課程」、訂單補「試單／注單／訂購」(外語會議中文紀要 16 份：訓練 5 份、訂單 2 份只用這些寫法)；「教育」不加 (安全議題也有「安全再教育」)
TOPIC_ANY = [["training", "訓練", "研修", "培訓", "課程"], ["safety", "security", "安全", "公安"], ["firmware", "韌體", "程式更新", "軟體更新", "固件"], ["order", "訂單", "試單", "注單", "訂購"]]


def build(lang):
    d = LANGS[lang]
    assert len(d["lines"]) == len(SPK), lang
    for k, vs in RECAP_ANY.items():
        d["recap_facts"][k] = d["recap_facts"].get(k, []) + [v for v in vs if v not in d["recap_facts"].get(k, [])]
    return {"schema": 1, "title": d["title"], "minutes": 2.3, "lang": lang, "facts": d["facts"], "recap_facts": d["recap_facts"],
            "topic_keywords": d["topic_keywords"], "topic_keywords_alt": TOPIC_ANY, "n_topics": 4, "voices": d["voices"],
            "lines": [[s, t] for s, t in zip(SPK, d["lines"])],
            "audio": {"file": f"meeting_{lang}_short.wav", "sr": 16000, "tts": "edge-tts", "gen": "tools/e2e/gen_lang_audio.py"}}


# 不是 en_short 翻譯版的會議 (P168)：產生 meeting_<名稱>.json，要寫名字才產 (不給語言＝只產上面的 *_short)
TALKS = {
    # 書店的會議，香港口語粵語：SenseVoice 粵語用字修正 (係／系、咗／左、返／反、俾) 的測資。口語字之外也放了不能改的詞
    # (系統、系列、關係、返回、俾斯麥、左邊、反對)。主題、人名、數字都和 short 系列不同，人名是虛構的。
    "yue_talk": {
        "title": "Cantonese test meeting 2 (yue_talk，口語粵語，書店會議)",
        "minutes": 3.2,
        "lang": "yue",
        "voices": {"A": "zh-HK-HiuMaanNeural", "B": "zh-HK-WanLungNeural", "C": "zh-HK-HiuGaaiNeural"},
        "topic_keywords": ["系統", "搬倉", "講座", "退書"],
        "topic_keywords_alt": [["system", "訂書"], ["倉庫", "新倉", "warehouse", "搬遷"], ["talk", "lecture", "俾斯麥"], ["出版社", "退貨", "return"]],
        "lines": [
            ["A", "好，人齊喇，我哋開始開會，今日主要講四件事，大家有咩意見隨時講。"],
            ["A", "第一件事係網上訂書系統，呢排成日出問題，好多客打電話嚟問。"],
            ["B", "係呀，上個禮拜日晚，個系統停咗90分鐘，啲客俾咗錢都收唔到確認信。"],
            ["B", "我哋查過，原來係部伺服器啲硬碟滿咗，所以寫唔到嘢入去。"],
            ["C", "咁啲客點呀？有冇退返錢俾佢哋？有冇打電話同佢哋講返聲？"],
            ["B", "有，一共有37個客，我哋已經將3700蚊全部退返俾佢哋。"],
            ["B", "仲有，個客撳返回掣嗰陣，會落多咗一張單，呢個問題都未搞掂，我哋會一齊改埋佢。"],
            ["A", "呢件事同舊系統有冇關係？"],
            ["B", "有關係，舊系統唔識處理返回嘅動作，子朗會喺11月24號之前換咗佢。"],
            ["A", "好，第二件事係搬倉。"],
            ["C", "新倉喺5樓左邊，比舊嗰個大咗25%，租約都簽咗喇。"],
            ["C", "但係搬運公司話冇車，最快都要12月7號先嚟得。"],
            ["C", "我哋有640箱書，佢哋話要搬4日先搬得晒，所以要早啲執定啲貨。"],
            ["A", "搬咁耐？門市唔可以冇書賣喎。"],
            ["C", "所以我叫美儀揀咗18箱好賣嘅系列小說，擺返喺門市度。"],
            ["B", "啲紙箱爛咗就唔好要喇，我哋買返啲新嘅啦。"],
            ["A", "得，搬倉呢件事就交俾美儀跟，叫佢聽日約搬運公司嚟睇場。"],
            ["B", "第三件事係歷史講座，今次講俾斯麥點樣統一德國，海報已經擺咗喺收銀處。"],
            ["B", "講者係大學嘅歷史老師，佢寫咗一本講俾斯麥嘅書，啱啱先出版。"],
            ["B", "場地坐得48人，報名好踴躍，而家淨返11個位。"],
            ["C", "有啲熟客話冇收到通知，係咪漏咗佢哋呀？"],
            ["B", "係，係我漏咗寄俾佢哋，今晚會補返封電郵俾佢哋。"],
            ["A", "嗰日人多，叫家欣早啲嚟開門，等啲客唔使喺門口等。"],
            ["A", "第四件事係退書。"],
            ["C", "出版社肯俾我哋退返520本書，但係話運費要我哋俾。"],
            ["C", "我反對喎，咁樣唔化算，不如同佢哋傾返個數，睇吓佢哋肯唔肯俾一半，肯嘅話我哋先至寄返啲書俾佢哋。"],
            ["A", "好，Winnie同出版社關係好，就由佢去講，星期二之前覆返我。"],
            ["B", "我總結返：子朗喺11月24號之前換咗舊系統，美儀跟搬倉，搬運公司12月7號嚟。"],
            ["C", "講座當日家欣負責開門，Winnie星期二之前同出版社傾掂運費。"],
            ["A", "冇其他嘢就散會喇，辛苦晒大家。"],
        ],
        "facts": {
            "T1系統-停機時間": ["90分鐘", "九十分鐘"], "T1系統-客人數": ["37個", "三十七個"], "T1系統-退款": ["3700", "三千七"],
            "T1系統-負責人": ["子朗"], "T1系統-期限": ["11月24號", "11月24日", "十一月二十四", "十一月廿四"],
            "T2搬倉-樓層": ["5樓", "五樓"], "T2搬倉-面積": ["25%", "百分之二十五", "百分之25", "百分之廿五"],
            "T2搬倉-日期": ["12月7號", "12月7日", "十二月七"], "T2搬倉-箱數": ["640箱", "六百四十箱"], "T2搬倉-天數": ["搬4日", "搬四日"],
            "T2搬倉-門市留書": ["18箱", "十八箱"], "T2搬倉-負責人": ["美儀"],
            "T3講座-主題": ["俾斯麥"], "T3講座-座位": ["48人", "四十八人"], "T3講座-剩餘": ["11個位", "十一個位"], "T3講座-負責人": ["家欣", "嘉欣"],
            "T4退書-數量": ["520本", "五百二十本"], "T4退書-負責人": ["Winnie"], "T4退書-期限": ["星期二", "禮拜二", "週二"],
        },
        # 紀要可能是書面中文或英文：另收這兩種寫法
        "recap_facts": {
            "R系統-負責人": ["子朗"], "R系統-日期": ["11月24號", "11月24日", "11/24", "November 24", "Nov 24", "24 November"],
            "R搬倉-負責人": ["美儀"], "R搬倉-日期": ["12月7號", "12月7日", "12/7", "December 7", "Dec 7", "7 December"],
            "R講座-負責人": ["家欣", "嘉欣"], "R退書-負責人": ["Winnie"], "R退書-期限": ["星期二", "禮拜二", "週二", "Tuesday", "Tue"],
        },
    },
}


def build_talk(name):
    d = TALKS[name]
    return {"schema": 1, "title": d["title"], "minutes": d["minutes"], "lang": d["lang"], "facts": d["facts"], "recap_facts": d["recap_facts"],
            "topic_keywords": d["topic_keywords"], "topic_keywords_alt": d["topic_keywords_alt"], "n_topics": len(d["topic_keywords"]),
            "voices": d["voices"], "lines": d["lines"],
            "audio": {"file": f"meeting_{name}.wav", "sr": 16000, "tts": "edge-tts", "gen": "tools/e2e/gen_lang_audio.py"}}


def main(argv=None):
    langs = sys.argv[1:] if argv is None else argv
    unknown = [x for x in langs if x not in LANGS and x not in TALKS]
    if unknown:
        raise SystemExit(f"沒有這個語言：{' '.join(unknown)} (有 {' '.join([*LANGS, *TALKS])})")
    for lang in langs or LANGS:
        talk = lang in TALKS
        path = os.path.join(OUT, f"meeting_{lang}.json" if talk else f"meeting_{lang}_short.json")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(build_talk(lang) if talk else build(lang), f, ensure_ascii=False, indent=1)
            f.write("\n")
        print("wrote", path)


if __name__ == "__main__":
    main()
