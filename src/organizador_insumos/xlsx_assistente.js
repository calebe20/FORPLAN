"use strict";

function criarXlsx(linhas) {
  const ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
  const rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
  const tipos = "application/vnd.openxmlformats-officedocument.spreadsheetml.";
  const xml = texto => String(texto ?? "").replace(/[&<>]/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  const dados = [["Descrição", "Código da família", "Grupo de serviço"], ...linhas];
  const linhasXml = dados.map((linha, i) => '<row r="' + (i + 1) + '">'
    + linha.map((v, j) => {
      const c = '<c r="' + "ABC"[j] + (i + 1) + '"';
      return j === 1 && i > 0 && /^[0-9]{1,10}$/.test(String(v))
        ? c + "><v>" + Number(v) + "</v></c>"
        : c + ' t="inlineStr"><is><t xml:space="preserve">' + xml(v) + "</t></is></c>";
    }).join("") + "</row>").join("");
  const relacao = (id, tipo, alvo) => '<Relationship Id="' + id + '" Type="' + rel
    + "/" + tipo + '" Target="' + alvo + '"/>';
  const relacoes = corpo => '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    + corpo + "</Relationships>";
  const partes = {
    "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      + '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      + '<Default Extension="xml" ContentType="application/xml"/>'
      + '<Override PartName="/xl/workbook.xml" ContentType="' + tipos + 'sheet.main+xml"/>'
      + '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="' + tipos + 'worksheet+xml"/></Types>',
    "_rels/.rels": relacoes(relacao("rId1", "officeDocument", "xl/workbook.xml")),
    "xl/workbook.xml": '<workbook xmlns="' + ns + '" xmlns:r="' + rel
      + '"><sheets><sheet name="Lotes" sheetId="1" r:id="rId1"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels": relacoes(relacao("rId1", "worksheet", "worksheets/sheet1.xml")),
    "xl/worksheets/sheet1.xml": '<worksheet xmlns="' + ns
      + '"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
      + '<sheetFormatPr defaultRowHeight="12"/><cols><col min="1" max="1" width="62" customWidth="1"/>'
      + '<col min="2" max="3" width="22" customWidth="1"/></cols><sheetData>'
      + linhasXml + '</sheetData><autoFilter ref="A1:C' + dados.length + '"/></worksheet>',
  };
  return zipSemCompressao(partes);
}

function zipSemCompressao(arquivos) {
  const encoder = new TextEncoder();
  const locais = [];
  const central = [];
  let posicao = 0;
  for (const [nome, texto] of Object.entries(arquivos)) {
    const caminho = encoder.encode(nome);
    const dados = encoder.encode(texto);
    let crc = 0xffffffff;
    for (const byte of dados) {
      crc ^= byte;
      for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
    }
    crc ^= 0xffffffff;
    const local = new Uint8Array(30 + caminho.length);
    const a = new DataView(local.buffer);
    a.setUint32(0, 0x04034b50, true);
    a.setUint16(4, 20, true);
    a.setUint32(14, crc, true);
    a.setUint32(18, dados.length, true);
    a.setUint32(22, dados.length, true);
    a.setUint16(26, caminho.length, true);
    local.set(caminho, 30);
    locais.push(local, dados);

    const membro = new Uint8Array(46 + caminho.length);
    const b = new DataView(membro.buffer);
    b.setUint32(0, 0x02014b50, true);
    b.setUint16(4, 20, true);
    b.setUint16(6, 20, true);
    b.setUint32(16, crc, true);
    b.setUint32(20, dados.length, true);
    b.setUint32(24, dados.length, true);
    b.setUint16(28, caminho.length, true);
    b.setUint32(42, posicao, true);
    membro.set(caminho, 46);
    central.push(membro);
    posicao += local.length + dados.length;
  }
  const fim = new Uint8Array(22);
  const a = new DataView(fim.buffer);
  a.setUint32(0, 0x06054b50, true);
  a.setUint16(8, central.length, true);
  a.setUint16(10, central.length, true);
  a.setUint32(12, central.reduce((total, parte) => total + parte.length, 0), true);
  a.setUint32(16, posicao, true);
  return [...locais, ...central, fim];
}
