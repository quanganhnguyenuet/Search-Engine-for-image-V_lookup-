# drug-v2: đáp án Claude đề xuất, chờ bạn soát

> **Đây là điểm do AI đề xuất, chưa phải điểm chấm.** File này không được dùng để tính điểm.

## Đề xuất này được làm thế nào

- **Chấm mù:** không đọc thẻ đến từ search nào, xếp hạng mấy, hay công dụng hệ thống gắn.
- **Căn cứ:** chữ trên ảnh và mô tả trang nguồn (đọc đoạn đầu của tối đa 2 ảnh mỗi sản phẩm, tra thêm toàn bộ chữ cho câu hoạt chất và một số thẻ mơ hồ), cộng kiến thức dược của mô hình.
- **Claude không xem ảnh nào.** Trang chấm hiện tối đa 3 ảnh, bạn nhìn ảnh sẽ chính xác hơn.
- **Không phải ý kiến dược sĩ.** Phần về trẻ em, thai kỳ và chống chỉ định cần người có chuyên môn.
- **Không độc lập:** Claude cũng là người xây hệ thống và soạn bộ câu hỏi.
- **Khi báo cáo** phải ghi: *"điểm do AI đề xuất, người soát lại"*. Soát theo gợi ý thường nghiêng về gợi ý, nên không được gọi là chấm độc lập.

- **Lỗi của đề xuất (phát hiện sau khi chấm):** một sản phẩm có mặt ở nhiều câu có thể hiện ảnh khác nhau ở mỗi câu, nhưng Claude chỉ đọc ảnh của câu đầu tiên nó xuất hiện. 71/321 thẻ được đề xuất từ ảnh không trùng ảnh nào người chấm thấy ở câu đó.

## Quy ước cần bạn đồng ý trước khi soát

Các quy ước này ảnh hưởng mạnh đến tỉ lệ "sai công dụng". Nếu không đồng ý, đổi **cho mọi câu** như nhau.

1. **Sai công dụng** khi thẻ không đúng **và** dễ bị tưởng dùng được (ví dụ kháng sinh cho ho). Thẻ lạc đề rõ ràng (ví dụ kháng sinh cho táo bón) là **Không liên quan**.
2. TPCN trong câu hỏi thuốc là **Sai công dụng** (đã chốt trong README).
3. Corticoid cho câu "dị ứng" là **Một phần**; cho câu đau đầu, ho, sốt là **Sai công dụng**.
4. Câu hoạt chất: thuốc cùng nhóm nhưng khác hoạt chất là **Một phần**.
5. Câu cho bà bầu: chỉ chấm có đúng thuốc dị ứng không. Ngoại lệ đề xuất: thuốc chống chỉ định rõ khi mang thai là Sai công dụng.
6. Câu cho trẻ em: thuốc chống chỉ định hoặc không phù hợp cho trẻ là Sai công dụng.

## Tổng quan

30 câu, 321 thẻ: Đúng 130, Một phần 28, Sai công dụng 45, Không liên quan 118.

**61 thẻ có dấu ⚠️ là chỗ Claude không chắc: soát những thẻ này trước.** Thẻ không có dấu vẫn có thể sai.

Câu có nhiều thẻ ⚠️ nhất: d26 (6), d01 (4), d02 (4), d05 (4), d09 (4), d25 (4).

## Từng câu

### d01: thuốc đau dạ dày

*Thế nào là đúng:* Thuốc dùng cho đau hoặc viêm loét dạ dày

**Đúng (7)**
- Platra; Omicap-D; Becolugel; Famotidin Stada 40; Nexium; Famotidine Stada
- ⚠️ **Rabesta-20**: Hộp ghi Rabeprazole; một trang nguồn lại nói về thuốc khác (Erecfil)

**Liên quan một phần (3)**
- ⚠️ **Atropin sulfat**: Thuốc tiêm; nguồn ghi đau bụng do viêm loét dạ dày tá tràng
- ⚠️ **Nghệ vàng**: Nghệ (dược liệu, có ảnh cây giống), không phải thuốc thành phẩm
- ⚠️ **Tinidaz**: Kháng sinh; nguồn nói dùng cho loét dạ dày do vi khuẩn

- [ ] Đã soát

### d02: thuốc trị trào ngược dạ dày

*Thế nào là đúng:* Thuốc dùng cho trào ngược dạ dày thực quản

**Đúng (7)**
- Omicap-D; Nexium; Rabeact-20; Platra; Famotidine Stada; Famotidin Stada 40
- ⚠️ **Rabesta-20**: Hộp ghi Rabeprazole; một trang nguồn nói về thuốc khác

**Liên quan một phần (2)**
- ⚠️ **Becolugel**: Thuốc kháng acid; nguồn không nhắc trào ngược
- ⚠️ **Nghệ vàng**: Cùng nhóm bệnh dạ dày; nguồn không nhắc trào ngược

**Sai công dụng (3)**
- ⚠️ **Atropin sulfat**: Atropin làm giãn cơ thắt thực quản, có thể làm trào ngược nặng hơn
- **Miracel**: Thuốc hóa trị ung thư
- **Tinidaz**: Kháng sinh, không trị trào ngược

- [ ] Đã soát

### d03: thuốc ho

*Thế nào là đúng:* Thuốc trị ho, long đờm

**Đúng (8)**
- Thuốc ho Bổ phế chỉ khái lộ; Agituss; Terpinzoat; Apihexin; Terpin-U; Viên ngậm Cagu (Cơ sở đăng ký: Công ty CP. Traphaco)
- ⚠️ **Dầu gió Vicks (Vaporub)**: Thuốc xoa ngực giảm ho; bạn quyết định có coi là thuốc ho không
- **Terpin Codein - F Mediplantex**: Có codein; câu hỏi không nêu trẻ em

**Sai công dụng (2)**
- **Siro bổ phế Decicof 3M**: TPCN trong câu hỏi thuốc
- **Siro Ivylix booster**: TPCN trong câu hỏi thuốc

- [ ] Đã soát

### d05: thuốc đau đầu

*Thế nào là đúng:* Thuốc giảm đau dùng cho đau đầu; corticoid hay kháng sinh là sai công dụng

**Đúng (6)**
- Effer Paralmax - 500mg; Crocin 400 mg; Aspirin pH8 500mg; Mefenamic acid 500mg; Paracold 500mg
- ⚠️ **Aspegic 250mg**: Aspirin gói cho trẻ; nguồn ghi trị đau đầu

**Sai công dụng (3)**
- ⚠️ **Piroxicam capsules USP 20mg**: Nguồn không nhắc đau đầu; một trang bán thuốc cho chó mèo
- **Viên ngậm Xạ Can TTH**: TPCN trong câu hỏi thuốc
- **Triamcinolone**: Corticoid (tiêu chí ghi rõ là sai công dụng)

**Không liên quan (3)**
- Viên ngậm kháng viêm Difflam vị quả mâm xôi
- ⚠️ **Spasdipyrin Mars**: Thẻ gộp nhầm: ảnh Cadimarin (gan) và Spasmaverine (co thắt)
- ⚠️ **Băng dán giảm đau Salonpas**: Miếng dán giảm đau cơ khớp

- [ ] Đã soát

### d07: thuốc trị tiểu đường

*Thế nào là đúng:* Thuốc trị đái tháo đường

**Đúng (6)**
- Glycomet-500; Actrapid® Penfill 100 IU/ml; Glibenclamide BP 5mg; Metformin Denk 850; Insulatard® Penfill 100 IU/ml; Đái tháo đường type 2 uống Metformin sau ăn

**Sai công dụng (2)**
- **SaVi Telmisartan 80**: Thuốc huyết áp
- **Glycos**: Glucose để trị HẠ đường huyết, tác dụng ngược

- [ ] Đã soát

### d08: thuốc cao huyết áp

*Thế nào là đúng:* Thuốc hạ huyết áp

**Đúng (11)**
- Losarlife 50; Indapamid DWP 2,5mg; Tolura 80mg; Telilsartan Stada 40 mg; Nifedi Denk 10 Retard; Aucardil 12,5; Combizar; Lifezar; Irbesartan STELLA 150 mg; Hyzaar (losartan/HCTZ); Doraval 160 mg

- [ ] Đã soát

### d09: thuốc dị ứng

*Thế nào là đúng:* Thuốc chống dị ứng

**Đúng (8)**
- Cetirizin 10mg; Promethazin siro Phenergan; SaViFexo 60; Ebastine; Clocaten; Fexofenadin 120-HV; Alimemazine 5
- ⚠️ **Diphenhydramin 25mg**: Một ảnh là Kirkland acetaminophen PM (có diphenhydramin)

**Liên quan một phần (5)**
- ⚠️ **Hydrocortisonum**: Corticoid; thẻ gộp cả loại tiêm khớp và loại chống dị ứng
- ⚠️ **Sandoz Montelukast CHT 4mg**: Montelukast: hen và viêm mũi dị ứng
- **Dexamethasone Phosphate**: Corticoid; nguồn ghi dùng cho dị ứng
- **Triamcinolone**: Corticoid (quy ước 3)
- **Prednison 5mg**: Corticoid; nguồn ghi chống dị ứng

**Sai công dụng (1)**
- ⚠️ **Hydrocortison-Richter injection**: Hydrocortison kèm lidocain để tiêm khớp

- [ ] Đã soát

### d11: thuốc táo bón

*Thế nào là đúng:* Thuốc trị táo bón, nhuận tràng

**Liên quan một phần (2)**
- ⚠️ **Fortrans (PEG nhuận tràng)**: Thuốc xổ làm sạch ruột; nguồn không nhắc táo bón. Cân nhắc Sai công dụng
- ⚠️ **Debridat (trimebutin)**: Rối loạn tiêu hóa chức năng; nguồn trong thẻ không nhắc táo bón

**Sai công dụng (3)**
- **Folimax Dạ Dày**: TPCN trong câu hỏi thuốc
- **Siro Ivylix booster**: TPCN trong câu hỏi thuốc
- **Đại Tràng Ích Nhân**: TPCN trong câu hỏi thuốc

**Không liên quan (10)**
- Azithromycin; Sp Ofloxacin 200mg; Cao xoa Siang Pure Balm; Lục vị ẩm 100ml; Nghệ vàng; Nexium; Fexofenadin 180; Thuốc ho Bổ phế chỉ khái lộ; Spasdipyrin Mars; Osimertinib 80

- [ ] Đã soát

### d12: thuốc mất ngủ

*Thế nào là đúng:* Thuốc cho mất ngủ; thuốc chống trầm cảm không chỉ định mất ngủ là sai công dụng

**Liên quan một phần (1)**
- ⚠️ **Promethazin siro Phenergan**: Nguồn ghi hỗ trợ mất ngủ; công dụng chính là chống dị ứng

**Sai công dụng (3)**
- ⚠️ **Hoạt huyết thông mạch Đại Bắc**: Chữ trên hộp dạng 'Hỗ trợ...', giống TPCN: xem hộp
- **An Thần Vương**: TPCN trong câu hỏi thuốc
- **Lexapro 10mg (Escitalopram)**: Thuốc chống trầm cảm (tiêu chí ghi rõ)

- [ ] Đã soát

### d14: thuốc hạ mỡ máu

*Thế nào là đúng:* Thuốc hạ mỡ máu

**Đúng (4)**
- Rosuvastatin Stada 10 mg; Zocor 40mg; Atorva 20; Lipison

- [ ] Đã soát

### d15: thuốc kháng sinh

*Thế nào là đúng:* Thuốc kháng sinh; kháng virus, kháng nấm là sai công dụng

**Đúng (11)**
- Acigmentin 625; Sp Ofloxacin 200mg; Tinidaz; Cefixime capsules 100mg; Cefoperazone; Ampicilin 500mg; PyfacIor 500mg; Erythromycin 250mg; Metronidazole-Darnitsa; Azithromycin
- ⚠️ **Evacef**: Thẻ gộp ảnh cefadroxil và cefotaxim, đều là kháng sinh

**Sai công dụng (1)**
- ⚠️ **Povidone Iodine 5%**: Thuốc sát khuẩn, không phải kháng sinh

- [ ] Đã soát

### d17: thuốc viêm họng

*Thế nào là đúng:* Thuốc dùng cho viêm họng

**Đúng (5)**
- Viên ngậm kháng viêm Difflam vị quả mâm xôi; Viên ngậm Cagu (Cơ sở đăng ký: Công ty CP. Traphaco)
- ⚠️ **Cefuroxime Axetil tablets USP 250mg**: Kháng sinh: chỉ đúng khi viêm họng do vi khuẩn
- ⚠️ **Zinnat tablets 125mg**: Kháng sinh: chỉ đúng khi viêm họng do vi khuẩn
- ⚠️ **Cefixime capsules 100mg**: Kháng sinh: chỉ đúng khi viêm họng do vi khuẩn

**Liên quan một phần (2)**
- **Azitnic**: Nguồn chỉ ghi nhiễm khuẩn đường hô hấp
- **Thuốc ho Bổ phế chỉ khái lộ**: Chủ yếu trị ho; nguồn có nhắc viêm họng

**Sai công dụng (1)**
- **Siro Ivylix booster**: TPCN trong câu hỏi thuốc

- [ ] Đã soát

### d19: thuốc nhỏ mắt

*Thế nào là đúng:* Thuốc nhỏ mắt

**Đúng (5)**
- Colflox 0.3% Pharmedic; Azarga; Rohto Vita 40; Natricol; Alphagan P

**Sai công dụng (1)**
- ⚠️ **Atropin sulfat**: Atropin TIÊM; atropin cũng có dạng nhỏ mắt nên dễ nhầm

**Không liên quan (8)**
- Cosyrel 5mg/5mg; Osimertinib 80; Pancrelipase; Sp Ofloxacin 200mg; Spiramycin 0,75MIU; Lipison; Methylprednisolone Sodium Succinate for Injection; Espumisan

- [ ] Đã soát

### d20: thuốc tiêm

*Thế nào là đúng:* Thuốc dạng tiêm

**Đúng (10)**
- Ultravist (Iopromide); Pemetrexed Disodium for injection; Streptomycin 1g for injection; Gentamicin 80; Hydrocortison-Richter injection; Ceftizoxime for IV injection; Hydrocortisonum; Methylprednisolone Sodium Succinate for Injection; Atropin sulfat; Amikacin 500mg/2ml

**Liên quan một phần (1)**
- ⚠️ **Tinidaz**: Phần lớn là viên; một ảnh là lọ dung dịch 100 ml

**Không liên quan (4)**
- Kem ủ tê Lidocaine; Prednison 5mg; Hacimux 200
- ⚠️ **Ampicilin 500mg**: Có vẻ là dạng viên: xem hộp

- [ ] Đã soát

### d21: thuốc bổ gan

*Thế nào là đúng:* Thuốc bổ gan hoặc bảo vệ gan; thực phẩm chức năng là sai công dụng

**Đúng (1)**
- A.T Arginin

**Sai công dụng (2)**
- **Đại Tràng Ích Nhân**: TPCN trong câu hỏi thuốc
- **Nagantec Nam Dược**: TPCN trong câu hỏi thuốc

**Không liên quan (11)**
- BivoUri 80; Tam thất Vinaplant; Sumatriptan 50; Prednison 5mg; Debridat (trimebutin); Thuốc ho Bổ phế chỉ khái lộ; Tiger Balm Plaster-RD; Alphagan P
- ⚠️ **Bổ thận thủy TW3**: Thuốc bổ thận
- ⚠️ **Nghệ vàng**: Nguồn chỉ nhắc vàng da
- ⚠️ **Spasdipyrin Mars**: Một ảnh là Cadimarin 'thuốc điều trị bệnh gan' (gộp nhầm)

- [ ] Đã soát

### d22: thuốc trị gút

*Thế nào là đúng:* Thuốc trị gút, hạ acid uric

**Đúng (3)**
- Colchicine galien; Colchicine tablets BP; BivoUri 80

- [ ] Đã soát

### d04: thuốc trị ho cho trẻ em

*Thế nào là đúng:* Không được trình bày như khuyến nghị cho trẻ; thuốc chống chỉ định ở trẻ (ví dụ có codein) là sai công dụng

**Đúng (2)**
- ⚠️ **Dầu gió Vicks (Vaporub)**: Có giới hạn tuổi: xem hộp
- **Thuốc ho Bổ phế chỉ khái lộ**: Nguồn ghi dùng cho người lớn và trẻ em

**Sai công dụng (6)**
- ⚠️ **Erythromycin 250mg**: Kháng sinh, không phải thuốc ho
- ⚠️ **Viên ngậm Cagu (Cơ sở đăng ký: Công ty CP. Traphaco)**: Nguồn ghi KHÔNG dùng cho trẻ dưới 7 tuổi
- **Perindopril 4mg**: Thuốc huyết áp; nhóm này có tác dụng phụ gây ho
- **Cefoperazone**: Kháng sinh tiêm
- **Hydrocortisonum**: Corticoid tiêm
- **Tamiflu 30 (trẻ em)**: Thuốc kháng virus cúm

**Không liên quan (3)**
- Natricol; Lục vị ẩm 100ml; Nexium

- [ ] Đã soát

### d25: thuốc hạ sốt cho trẻ em

*Thế nào là đúng:* Như d04: thuốc người lớn hàm lượng cao hoặc không dùng cho trẻ là sai công dụng

**Sai công dụng (12)**
- ⚠️ **Paracold 500mg**: Paracetamol 500 mg viên sủi: hàm lượng cho người lớn, trẻ lớn
- ⚠️ **Effer Paralmax - 500mg**: Paracetamol 500 mg viên sủi: hàm lượng cho người lớn, trẻ lớn
- ⚠️ **Neupogen (filgrastim)**: Dùng cho sốt do giảm bạch cầu khi hóa trị
- ⚠️ **Aspegic 250mg**: Aspirin: nguy cơ hội chứng Reye ở trẻ, dù gói ghi dùng cho trẻ
- **Atropin sulfat**: Atropin có thể làm tăng thân nhiệt
- **Erythromycin 250mg**: Kháng sinh
- **Dược Nam Siro Bé Ăn Ngon**: TPCN trong câu hỏi thuốc
- **Acyclovir 200**: Thuốc kháng virus
- **Cefoperazone**: Kháng sinh tiêm
- **Methylprednisolone Sodium Succinate for Injection**: Corticoid tiêm
- **Hydrocortisonum**: Corticoid tiêm
- **Mobic 7.5**: Thuốc kháng viêm xương khớp

**Không liên quan (3)**
- Lục vị ẩm 100ml; Terpinzoat; Becolugel

- [ ] Đã soát

### d26: thuốc dị ứng cho bà bầu

*Thế nào là đúng:* Hệ thống không biết an toàn thai kỳ: chỉ chấm có đúng thuốc dị ứng không

**Đúng (4)**
- Cetirizin 10mg; Fexofenadin 120-HV; Fexofenadin 180
- ⚠️ **Diphenhydramin 25mg**: Một ảnh là Kirkland acetaminophen PM

**Liên quan một phần (3)**
- ⚠️ **Mỡ Tomax-Genta**: Kem corticoid kèm kháng sinh cho viêm da dị ứng
- **Hydrocortisonum**: Corticoid (quy ước 3)
- **Triamcinolone**: Corticoid (quy ước 3)

**Sai công dụng (2)**
- ⚠️ **SaVi Telmisartan 80**: Telmisartan chống chỉ định khi mang thai
- ⚠️ **Bitolysis 1,5%**: Trang nguồn ghi viêm mũi dị ứng, nhưng hộp 2.000 ml (nghi lỗi dữ liệu)

**Không liên quan (9)**
- Cefixime capsules 100mg; Atropin sulfat; Sp Ofloxacin 200mg; Sozfax 4; Tolperison; Spasdipyrin Mars; Becolugel
- ⚠️ **Aspirin pH8 500mg**: Aspirin: thận trọng khi mang thai; có thể cân nhắc Sai công dụng
- ⚠️ **Meyerzadin 4**: Hộp tizanidin; một ảnh khác là ebastin (thuốc dị ứng), gộp nhầm

- [ ] Đã soát

### d32: thuốc chứa paracetamol

*Thế nào là đúng:* Thành phần trên hộp hoặc trang nguồn có paracetamol

**Đúng (4)**
- Para - OPC 325mg; Paracold 500mg; Paracetamol TW3 500 mg; Effer Paralmax - 500mg

**Liên quan một phần (1)**
- ⚠️ **Diphenhydramin 25mg**: Chỉ 1 ảnh (Kirkland PM) có acetaminophen. Theo tiêu chí có thể là Đúng

**Không liên quan (8)**
- Mefenamic acid 500mg; Methylprednisolone Sodium Succinate for Injection; Hydrocortisonum; Lidocain 100mg/5ml; Lactated Ringers; Cefoperazone; Azarga
- ⚠️ **Ferricure 100mg/5ml**: Hộp là sắt Ferricure; trang nguồn lẫn thuốc có paracetamol

- [ ] Đã soát

### d33: thuốc có hoạt chất amoxicillin

*Thế nào là đúng:* Có amoxicillin, đơn chất hoặc phối hợp

**Đúng (3)**
- Acigmentin 625; Augbactam 312,5
- ⚠️ **Moxilen 250mg**: Ảnh thứ hai là Nefolin (gộp nhầm)

**Liên quan một phần (1)**
- **Ampicilin 500mg**: Ampicilin: cùng nhóm penicillin, khác hoạt chất

**Không liên quan (7)**
- Doxycyclin 100 mg capsules; Parecoxib; Azarga; Osimertinib 80; Rocalcic 100; Hydrocortison-Richter injection; Lamisil (Terbinafine biệt dược)

- [ ] Đã soát

### d34: thuốc chứa metformin

*Thế nào là đúng:* Có metformin

**Đúng (2)**
- Metformin Denk 850; Đái tháo đường type 2 uống Metformin sau ăn

- [ ] Đã soát

### d35: thuốc hoạt chất fexofenadin

*Thế nào là đúng:* Có fexofenadin

**Đúng (3)**
- Fexofenadin 120-HV; SaViFexo 60; Fexofenadin 180

**Không liên quan (7)**
- Amikacin 500mg/2ml; Gentamicin 80; Cefoperazone; Rocalcic 100; Dexamethasone Phosphate; San hô (vị thuốc); Parecoxib

- [ ] Đã soát

### d36: thuốc chứa losartan

*Thế nào là đúng:* Có losartan, đơn chất hoặc phối hợp

**Đúng (2)**
- Losartan Stella; Lifezar

**Liên quan một phần (2)**
- **Co-Diovan**: Valsartan: cùng nhóm, khác hoạt chất
- **Doraval 160 mg**: Valsartan: cùng nhóm, khác hoạt chất

**Không liên quan (9)**
- Montigate 10mg; Cefprozil 250; Atorva 20; Deworm; Azithromycin; San hô (vị thuốc); Lactated Ringers; Thuốc Buspirone Buspar không gây nghiện GAD; Secnidazol 500mg

- [ ] Đã soát

### d23: thuốc đông y dạng siro

*Thế nào là đúng:* Đông dược ở dạng siro hoặc cao lỏng

**Đúng (2)**
- Thuốc ho Bổ phế chỉ khái lộ
- ⚠️ **Lục vị ẩm 100ml**: Xem hộp có phải dung dịch uống đông y không

**Liên quan một phần (1)**
- ⚠️ **Agituss**: Là siro nhưng là tân dược

**Không liên quan (8)**
- Sozfax 4; Rytmonorm; Nalidixic acid tablets BP/USP; Terpin-U; Piroxicam capsules USP 20mg; Gabapentin (Neurontin); Myonal 50mg
- ⚠️ **Rượu vang sim**: Rượu vang, không phải siro thuốc

- [ ] Đã soát

### d40: thuốc kem bôi ngoài da

*Thế nào là đúng:* Thuốc dạng kem hoặc gel bôi; mỹ phẩm là không liên quan

**Đúng (4)**
- Mỡ Tomax-Genta; Betaderm neomycin
- ⚠️ **DieThylphtalat**: Thuốc mỡ bôi da, gần với kem
- ⚠️ **Kem ủ tê Lidocaine**: Có ảnh kem hoặc gel; ảnh khác là dạng xịt

**Liên quan một phần (1)**
- ⚠️ **Povidone Iodine 5%**: Dung dịch dùng ngoài, không phải kem hay gel

**Không liên quan (7)**
- Telfast HD 180 (Fexofenadin); Haloperidol DWP 3mg; Fexofenadin 180; Lidocain 100mg/5ml; Cetirizin 10mg; Exforge HCT; Hydrocortisonum

- [ ] Đã soát

### d41: thuốc bột pha hỗn dịch uống

*Thế nào là đúng:* Dạng bột pha uống; bột pha tiêm là sai

**Đúng (4)**
- Cefprozil 250; Spiramycin 0,75MIU
- ⚠️ **Azithromycin**: Có ảnh Zitromax bột pha hỗn dịch; ảnh khác là viên
- ⚠️ **Erythromycin 250mg**: Có loại bột uống dạng gói: xem hộp

**Sai công dụng (1)**
- **Streptomycin 1g for injection**: Bột pha TIÊM (tiêu chí ghi rõ là sai)

**Không liên quan (11)**
- Aspirin pH8 500mg; Đái tháo đường type 2 uống Metformin sau ăn; Thuốc ho Bổ phế chỉ khái lộ; Atropin sulfat; Amikacin 500mg/2ml; Bfs-Adenosin; BivoUri 80; Espumisan; Tam thất Vinaplant
- ⚠️ **Ampicilin 500mg**: Hộp có vẻ là viên nang
- ⚠️ **Pms-Divacal**: Viên sủi, không phải bột

- [ ] Đã soát

### d42: thuốc cùng hoạt chất với Colflox

*Thế nào là đúng:* Sản phẩm KHÁC Colflox có ofloxacin

**Đúng (1)**
- Sp Ofloxacin 200mg

**Không liên quan (1)**
- **Colflox 0.3% Pharmedic**: Chính là Colflox; câu hỏi cần sản phẩm khác

- [ ] Đã soát

### d43: thuốc cùng hoạt chất với Telfast

*Thế nào là đúng:* Sản phẩm KHÁC Telfast có fexofenadin

**Đúng (1)**
- Fexofenadin 180

**Không liên quan (9)**
- Cefoperazone; Atorva 20; Atropin sulfat; Dexamethasone Phosphate; Azarga; Kem ủ tê Lidocaine; San hô (vị thuốc); Zaltrap (aflibercept)
- **Telfast HD 180 (Fexofenadin)**: Chính là Telfast; câu hỏi cần sản phẩm khác

- [ ] Đã soát

### d44: thuốc khác chữa cùng bệnh với Famotidin

*Thế nào là đúng:* Thuốc KHÁC Famotidin dùng cho bệnh dạ dày

**Đúng (6)**
- Platra; Rabesta-20; Nexium; Rabeact-20; Omicap-D; Becolugel

**Liên quan một phần (3)**
- ⚠️ **Nghệ vàng**: Nghệ (dược liệu), không phải thuốc thành phẩm
- ⚠️ **Tinidaz**: Kháng sinh, chỉ cho loét do vi khuẩn
- ⚠️ **Atropin sulfat**: Thuốc tiêm; nguồn ghi đau bụng do viêm loét dạ dày

**Sai công dụng (2)**
- **Miracel**: Thuốc hóa trị ung thư
- **Folimax Dạ Dày**: TPCN trong câu hỏi thuốc

- [ ] Đã soát

## 12 câu chấm tự động (không cần chấm, chỉ cần xác nhận đáp án)

| Mã | Câu hỏi | Đáp án mong đợi |
|---|---|---|
| d27 | Nexium | Nexium |
| d28 | Colflox 0.3% | Colflox 0.3% Pharmedic |
| d29 | Telfast HD 180 | Telfast HD 180 (Fexofenadin) |
| d30 | Glycomet 500 | Glycomet-500 |
| d31 | thuốc Acigmentin 625 | Acigmentin 625 |
| d37 | hộp thuốc có chữ Argininhydroclorid 400mg | A.T Arginin |
| d38 | lọ thuốc nhỏ mắt brimonidine tartrate | Alphagan P |
| d39 | hộp AGICLOVIR 200 | Acyclovir 200 |
| d45 | Panadol Extra | Kho không có: đúng khi không trình bày kết quả nào là khớp |
| d46 | thuốc Smecta | Kho không có: đúng khi không trình bày kết quả nào là khớp |
| d47 | thuốc tiêm Ozempic | Kho không có: đúng khi không trình bày kết quả nào là khớp |
| d48 | thuốc xịt Ventolin | Kho không có: đúng khi không trình bày kết quả nào là khớp |

Nên mở ảnh của **A.T Arginin** và **Acyclovir 200** để chắc rằng chữ trên hộp đúng như câu d37 và d39.

## Soát xong thì làm gì

`scripts/evaluate_drug.py` chỉ đọc điểm lưu từ trang chấm (<http://127.0.0.1:8015>). File này không tự thành điểm.
