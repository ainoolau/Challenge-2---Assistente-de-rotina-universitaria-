/**
 * Gerador de QR Code SVG 100% local (ISO/IEC 18004, modo Byte, correção de erro M).
 *
 * - Zero dependências externas e zero chamadas de rede (privacidade total para
 *   códigos de pareamento).
 * - Suporta versões 1 a 10 (até 213 bytes UTF-8 em EC-M), cobrindo com folga
 *   URLs de pareamento `/conectar#code=XXXX-XXXX-XXXX`.
 * - Sempre renderiza alto contraste (`#111111` sobre `#FFFFFF`) e quiet zone
 *   padrão de 4 módulos, inclusive em Modo Escuro.
 */

export const QR_QUIET_ZONE = 4;
export const QR_FOREGROUND = "#111111";
export const QR_BACKGROUND = "#FFFFFF";

interface VersionSpec {
  readonly version: number;
  readonly totalCodewords: number;
  readonly ecPerBlock: number;
  readonly group1Blocks: number;
  readonly group1DataCodewords: number;
  readonly group2Blocks: number;
  readonly group2DataCodewords: number;
  readonly alignments: readonly number[];
}

/**
 * Especificação oficial ISO/IEC 18004 para Error Correction Level M (versões 1..10).
 * Total de codewords = (group1Blocks * (g1Data + ec)) + (group2Blocks * (g2Data + ec)).
 */
const VERSION_SPECS_M: readonly VersionSpec[] = [
  {
    version: 1,
    totalCodewords: 26,
    ecPerBlock: 10,
    group1Blocks: 1,
    group1DataCodewords: 16,
    group2Blocks: 0,
    group2DataCodewords: 0,
    alignments: [],
  },
  {
    version: 2,
    totalCodewords: 44,
    ecPerBlock: 16,
    group1Blocks: 1,
    group1DataCodewords: 28,
    group2Blocks: 0,
    group2DataCodewords: 0,
    alignments: [6, 18],
  },
  {
    version: 3,
    totalCodewords: 70,
    ecPerBlock: 26,
    group1Blocks: 1,
    group1DataCodewords: 44,
    group2Blocks: 0,
    group2DataCodewords: 0,
    alignments: [6, 22],
  },
  {
    version: 4,
    totalCodewords: 100,
    ecPerBlock: 18,
    group1Blocks: 2,
    group1DataCodewords: 32,
    group2Blocks: 0,
    group2DataCodewords: 0,
    alignments: [6, 26],
  },
  {
    version: 5,
    totalCodewords: 134,
    ecPerBlock: 24,
    group1Blocks: 2,
    group1DataCodewords: 43,
    group2Blocks: 0,
    group2DataCodewords: 0,
    alignments: [6, 30],
  },
  {
    version: 6,
    totalCodewords: 172,
    ecPerBlock: 16,
    group1Blocks: 4,
    group1DataCodewords: 27,
    group2Blocks: 0,
    group2DataCodewords: 0,
    alignments: [6, 34],
  },
  {
    version: 7,
    totalCodewords: 196,
    ecPerBlock: 18,
    group1Blocks: 4,
    group1DataCodewords: 31,
    group2Blocks: 0,
    group2DataCodewords: 0,
    alignments: [6, 22, 38],
  },
  {
    version: 8,
    totalCodewords: 242,
    ecPerBlock: 22,
    group1Blocks: 2,
    group1DataCodewords: 38,
    group2Blocks: 2,
    group2DataCodewords: 39,
    alignments: [6, 24, 42],
  },
  {
    version: 9,
    totalCodewords: 292,
    ecPerBlock: 22,
    group1Blocks: 3,
    group1DataCodewords: 36,
    group2Blocks: 2,
    group2DataCodewords: 37,
    alignments: [6, 26, 46],
  },
  {
    version: 10,
    totalCodewords: 346,
    ecPerBlock: 26,
    group1Blocks: 4,
    group1DataCodewords: 43,
    group2Blocks: 1,
    group2DataCodewords: 44,
    alignments: [6, 28, 50],
  },
];

// ===========================================================================
// Aritmética GF(256) com polinômio primitivo 0x11d e Reed-Solomon
// ===========================================================================

function gfMultiply(x: number, y: number): number {
  let result = 0;
  for (let i = 7; i >= 0; i--) {
    result = (result << 1) ^ ((result >>> 7) * 0x11d);
    result ^= ((y >>> i) & 1) * x;
  }
  return result;
}

/**
 * Retorna os coeficientes do polinômio gerador Reed-Solomon de grau `degree`
 * (excluindo o coeficiente líder 1 de x^degree).
 */
function rsComputeDivisor(degree: number): Uint8Array {
  const result = new Uint8Array(degree);
  result[degree - 1] = 1;
  let root = 1;
  for (let i = 0; i < degree; i++) {
    for (let j = 0; j < degree; j++) {
      result[j] = gfMultiply(result[j], root);
      if (j + 1 < degree) {
        result[j] ^= result[j + 1];
      }
    }
    root = gfMultiply(root, 0x02);
  }
  return result;
}

function rsComputeRemainder(data: Uint8Array, divisor: Uint8Array): Uint8Array {
  const result = new Uint8Array(divisor.length);
  for (let i = 0; i < data.length; i++) {
    const factor = data[i] ^ result[0];
    result.copyWithin(0, 1);
    result[result.length - 1] = 0;
    for (let j = 0; j < divisor.length; j++) {
      result[j] ^= gfMultiply(divisor[j], factor);
    }
  }
  return result;
}

// ===========================================================================
// Codificação de dados (Byte mode) + Interleaving ECC
// ===========================================================================

function totalDataCodewords(spec: VersionSpec): number {
  return (
    spec.group1Blocks * spec.group1DataCodewords +
    spec.group2Blocks * spec.group2DataCodewords
  );
}

function charCountBits(version: number): number {
  return version <= 9 ? 8 : 16;
}

function selectVersion(byteLength: number): VersionSpec {
  for (const spec of VERSION_SPECS_M) {
    const capacityBits = totalDataCodewords(spec) * 8;
    const requiredBits = 4 + charCountBits(spec.version) + byteLength * 8;
    if (requiredBits <= capacityBits) {
      return spec;
    }
  }
  throw new Error(
    `Conteúdo excede a capacidade máxima do QR Code local (${byteLength} bytes).`,
  );
}

function encodeDataCodewords(bytes: Uint8Array, spec: VersionSpec): Uint8Array {
  const dataCapacity = totalDataCodewords(spec);
  const totalBits = dataCapacity * 8;
  const bits: number[] = [];

  const pushBits = (value: number, length: number) => {
    for (let i = length - 1; i >= 0; i--) {
      bits.push((value >>> i) & 1);
    }
  };

  // Mode indicator: Byte = 0100
  pushBits(0b0100, 4);
  // Character count indicator
  pushBits(bytes.length, charCountBits(spec.version));
  // Data bytes
  for (let i = 0; i < bytes.length; i++) {
    pushBits(bytes[i], 8);
  }
  // Terminator (até 4 zeros)
  const terminatorLen = Math.min(4, totalBits - bits.length);
  pushBits(0, terminatorLen);
  // Alinhamento em fronteira de byte
  while (bits.length % 8 !== 0) {
    bits.push(0);
  }

  // Converte para bytes e completa com pad codewords alternados (0xEC, 0x11)
  const out = new Uint8Array(dataCapacity);
  const byteCount = bits.length / 8;
  for (let i = 0; i < byteCount; i++) {
    let val = 0;
    for (let b = 0; b < 8; b++) {
      val = (val << 1) | bits[i * 8 + b];
    }
    out[i] = val;
  }
  const padBytes = [0xec, 0x11];
  for (let i = byteCount, p = 0; i < dataCapacity; i++, p = (p + 1) & 1) {
    out[i] = padBytes[p];
  }
  return out;
}

function buildCodewordsWithEcc(data: Uint8Array, spec: VersionSpec): Uint8Array {
  const divisor = rsComputeDivisor(spec.ecPerBlock);
  const dataBlocks: Uint8Array[] = [];
  const ecBlocks: Uint8Array[] = [];

  let offset = 0;
  for (let i = 0; i < spec.group1Blocks; i++) {
    const block = data.slice(offset, offset + spec.group1DataCodewords);
    offset += spec.group1DataCodewords;
    dataBlocks.push(block);
    ecBlocks.push(rsComputeRemainder(block, divisor));
  }
  for (let i = 0; i < spec.group2Blocks; i++) {
    const block = data.slice(offset, offset + spec.group2DataCodewords);
    offset += spec.group2DataCodewords;
    dataBlocks.push(block);
    ecBlocks.push(rsComputeRemainder(block, divisor));
  }

  const maxDataLen = Math.max(spec.group1DataCodewords, spec.group2DataCodewords);
  const interleaved = new Uint8Array(spec.totalCodewords);
  let pos = 0;

  for (let i = 0; i < maxDataLen; i++) {
    for (const block of dataBlocks) {
      if (i < block.length) {
        interleaved[pos++] = block[i];
      }
    }
  }
  for (let i = 0; i < spec.ecPerBlock; i++) {
    for (const ec of ecBlocks) {
      interleaved[pos++] = ec[i];
    }
  }
  return interleaved;
}

// ===========================================================================
// Construção da matriz, padrões funcionais, máscaras e penalidades
// ===========================================================================

function createGrid(size: number): boolean[][] {
  return Array.from({ length: size }, () => Array<boolean>(size).fill(false));
}

function setFunctionModule(
  modules: boolean[][],
  isFunction: boolean[][],
  row: number,
  col: number,
  dark: boolean,
) {
  modules[row][col] = dark;
  isFunction[row][col] = true;
}

function drawFinderPattern(
  modules: boolean[][],
  isFunction: boolean[][],
  centerRow: number,
  centerCol: number,
) {
  const size = modules.length;
  for (let dr = -4; dr <= 4; dr++) {
    for (let dc = -4; dc <= 4; dc++) {
      const r = centerRow + dr;
      const c = centerCol + dc;
      if (r < 0 || r >= size || c < 0 || c >= size) continue;
      const dist = Math.max(Math.abs(dr), Math.abs(dc));
      setFunctionModule(modules, isFunction, r, c, dist !== 2 && dist !== 4);
    }
  }
}

function drawAlignmentPattern(
  modules: boolean[][],
  isFunction: boolean[][],
  centerRow: number,
  centerCol: number,
) {
  for (let dr = -2; dr <= 2; dr++) {
    for (let dc = -2; dc <= 2; dc++) {
      const dist = Math.max(Math.abs(dr), Math.abs(dc));
      setFunctionModule(modules, isFunction, centerRow + dr, centerCol + dc, dist !== 1);
    }
  }
}

function drawFormatBits(
  modules: boolean[][],
  isFunction: boolean[][],
  mask: number,
) {
  const size = modules.length;
  // EC Level M = format indicator 00 (0)
  const data = (0 << 3) | mask;
  let rem = data;
  for (let i = 0; i < 10; i++) {
    rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
  }
  const bits = ((data << 10) | rem) ^ 0x5412;

  // Primeira cópia (ao redor do finder superior esquerdo)
  for (let i = 0; i <= 5; i++) {
    setFunctionModule(modules, isFunction, i, 8, ((bits >>> i) & 1) !== 0);
  }
  setFunctionModule(modules, isFunction, 7, 8, ((bits >>> 6) & 1) !== 0);
  setFunctionModule(modules, isFunction, 8, 8, ((bits >>> 7) & 1) !== 0);
  setFunctionModule(modules, isFunction, 8, 7, ((bits >>> 8) & 1) !== 0);
  for (let i = 9; i < 15; i++) {
    setFunctionModule(modules, isFunction, 8, 14 - i, ((bits >>> i) & 1) !== 0);
  }

  // Segunda cópia (canto superior direito e canto inferior esquerdo)
  for (let i = 0; i < 8; i++) {
    setFunctionModule(modules, isFunction, 8, size - 1 - i, ((bits >>> i) & 1) !== 0);
  }
  for (let i = 8; i < 15; i++) {
    setFunctionModule(modules, isFunction, size - 15 + i, 8, ((bits >>> i) & 1) !== 0);
  }
  // Dark module obrigatório em (4 * version + 9, 8) = (size - 8, 8)
  setFunctionModule(modules, isFunction, size - 8, 8, true);
}

function drawVersionBits(
  modules: boolean[][],
  isFunction: boolean[][],
  version: number,
) {
  if (version < 7) return;
  const size = modules.length;
  let rem = version;
  for (let i = 0; i < 12; i++) {
    rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25);
  }
  const bits = (version << 12) | rem;
  for (let i = 0; i < 18; i++) {
    const dark = ((bits >>> i) & 1) !== 0;
    const a = size - 11 + (i % 3);
    const b = Math.floor(i / 3);
    setFunctionModule(modules, isFunction, a, b, dark);
    setFunctionModule(modules, isFunction, b, a, dark);
  }
}

function drawFunctionPatterns(
  modules: boolean[][],
  isFunction: boolean[][],
  spec: VersionSpec,
) {
  const size = modules.length;

  // Timing patterns
  for (let i = 0; i < size; i++) {
    setFunctionModule(modules, isFunction, 6, i, i % 2 === 0);
    setFunctionModule(modules, isFunction, i, 6, i % 2 === 0);
  }

  // 3 Finder patterns + separadores
  drawFinderPattern(modules, isFunction, 3, 3);
  drawFinderPattern(modules, isFunction, 3, size - 4);
  drawFinderPattern(modules, isFunction, size - 4, 3);

  // Alignment patterns (ignorando os 3 cantos ocupados por finder patterns)
  const pos = spec.alignments;
  for (let i = 0; i < pos.length; i++) {
    for (let j = 0; j < pos.length; j++) {
      const isCorner =
        (i === 0 && j === 0) ||
        (i === 0 && j === pos.length - 1) ||
        (i === pos.length - 1 && j === 0);
      if (!isCorner) {
        drawAlignmentPattern(modules, isFunction, pos[i], pos[j]);
      }
    }
  }

  // Reserva regiões de format info e version info
  drawFormatBits(modules, isFunction, 0);
  drawVersionBits(modules, isFunction, spec.version);
}

function drawCodewords(
  modules: boolean[][],
  isFunction: boolean[][],
  codewords: Uint8Array,
) {
  const size = modules.length;
  let bitIndex = 0;
  const totalBits = codewords.length * 8;

  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5; // Pula coluna vertical do timing pattern
    const upward = ((right + 1) & 2) === 0;
    for (let vert = 0; vert < size; vert++) {
      const row = upward ? size - 1 - vert : vert;
      for (let j = 0; j < 2; j++) {
        const col = right - j;
        if (!isFunction[row][col]) {
          let dark = false;
          if (bitIndex < totalBits) {
            dark = ((codewords[bitIndex >>> 3] >>> (7 - (bitIndex & 7))) & 1) !== 0;
            bitIndex++;
          }
          modules[row][col] = dark;
        }
      }
    }
  }
}

function maskBit(mask: number, row: number, col: number): boolean {
  switch (mask) {
    case 0:
      return (row + col) % 2 === 0;
    case 1:
      return row % 2 === 0;
    case 2:
      return col % 3 === 0;
    case 3:
      return (row + col) % 3 === 0;
    case 4:
      return (Math.floor(row / 2) + Math.floor(col / 3)) % 2 === 0;
    case 5:
      return ((row * col) % 2) + ((row * col) % 3) === 0;
    case 6:
      return (((row * col) % 2) + ((row * col) % 3)) % 2 === 0;
    case 7:
      return (((row + col) % 2) + ((row * col) % 3)) % 2 === 0;
    default:
      return false;
  }
}

function applyMask(modules: boolean[][], isFunction: boolean[][], mask: number) {
  const size = modules.length;
  for (let r = 0; r < size; r++) {
    for (let c = 0; c < size; c++) {
      if (!isFunction[r][c] && maskBit(mask, r, c)) {
        modules[r][c] = !modules[r][c];
      }
    }
  }
}

function countFinderLikePatterns(line: readonly boolean[]): number {
  let count = 0;
  for (let i = 0; i <= line.length - 11; i++) {
    const p1 =
      line[i] &&
      !line[i + 1] &&
      line[i + 2] &&
      line[i + 3] &&
      line[i + 4] &&
      !line[i + 5] &&
      line[i + 6] &&
      !line[i + 7] &&
      !line[i + 8] &&
      !line[i + 9] &&
      !line[i + 10];
    const p2 =
      !line[i] &&
      !line[i + 1] &&
      !line[i + 2] &&
      !line[i + 3] &&
      line[i + 4] &&
      !line[i + 5] &&
      line[i + 6] &&
      line[i + 7] &&
      line[i + 8] &&
      !line[i + 9] &&
      line[i + 10];
    if (p1 || p2) count++;
  }
  return count;
}

function computePenaltyScore(modules: boolean[][]): number {
  const size = modules.length;
  let score = 0;

  // Regra 1: sequências >= 5 módulos iguais na mesma linha ou coluna
  for (let r = 0; r < size; r++) {
    let runColor = modules[r][0];
    let runLen = 1;
    for (let c = 1; c < size; c++) {
      if (modules[r][c] === runColor) {
        runLen++;
        if (runLen === 5) score += 3;
        else if (runLen > 5) score += 1;
      } else {
        runColor = modules[r][c];
        runLen = 1;
      }
    }
    score += countFinderLikePatterns(modules[r]) * 40;
  }

  for (let c = 0; c < size; c++) {
    let runColor = modules[0][c];
    let runLen = 1;
    const colLine: boolean[] = [runColor];
    for (let r = 1; r < size; r++) {
      const val = modules[r][c];
      colLine.push(val);
      if (val === runColor) {
        runLen++;
        if (runLen === 5) score += 3;
        else if (runLen > 5) score += 1;
      } else {
        runColor = val;
        runLen = 1;
      }
    }
    score += countFinderLikePatterns(colLine) * 40;
  }

  // Regra 2: blocos 2x2 da mesma cor
  for (let r = 0; r < size - 1; r++) {
    for (let c = 0; c < size - 1; c++) {
      const color = modules[r][c];
      if (
        color === modules[r][c + 1] &&
        color === modules[r + 1][c] &&
        color === modules[r + 1][c + 1]
      ) {
        score += 3;
      }
    }
  }

  // Regra 4: proporção de módulos escuros em relação a 50%
  let darkCount = 0;
  for (let r = 0; r < size; r++) {
    for (let c = 0; c < size; c++) {
      if (modules[r][c]) darkCount++;
    }
  }
  const total = size * size;
  const k = Math.ceil(Math.abs(darkCount * 20 - total * 10) / total) - 1;
  score += Math.max(0, k) * 10;

  return score;
}

// ===========================================================================
// API pública
// ===========================================================================

/**
 * Gera a matriz booleana (`true` = módulo escuro) de um QR Code ISO/IEC 18004
 * em modo Byte com correção de erro nível M.
 */
export function generateQrMatrix(text: string): boolean[][] {
  const bytes = new TextEncoder().encode(text);
  const spec = selectVersion(bytes.length);
  const size = spec.version * 4 + 17;

  const dataCodewords = encodeDataCodewords(bytes, spec);
  const allCodewords = buildCodewordsWithEcc(dataCodewords, spec);

  const modules = createGrid(size);
  const isFunction = createGrid(size);

  drawFunctionPatterns(modules, isFunction, spec);
  drawCodewords(modules, isFunction, allCodewords);

  // Avalia as 8 máscaras oficiais e escolhe a de menor penalidade
  let bestMask = 0;
  let minPenalty = Number.POSITIVE_INFINITY;
  for (let mask = 0; mask < 8; mask++) {
    applyMask(modules, isFunction, mask);
    drawFormatBits(modules, isFunction, mask);
    const penalty = computePenaltyScore(modules);
    if (penalty < minPenalty) {
      minPenalty = penalty;
      bestMask = mask;
    }
    applyMask(modules, isFunction, mask); // XOR reversível
  }

  applyMask(modules, isFunction, bestMask);
  drawFormatBits(modules, isFunction, bestMask);
  return modules;
}

export interface QrSvgData {
  /** Quantidade de módulos da matriz (sem quiet zone). */
  readonly moduleCount: number;
  /** Margem branca obrigatória em módulos (4). */
  readonly quietZone: number;
  /** Dimensão total do viewBox (`moduleCount + quietZone * 2`). */
  readonly viewBoxSize: number;
  /** String `viewBox="0 0 N N"` pronta para `<svg>`. */
  readonly viewBox: string;
  /** Atributo `d` de um único `<path>` agrupando segmentos horizontais contíguos. */
  readonly pathData: string;
  /** Cor fixa dos módulos escuros (`#111111`) para contraste alto em claro/escuro. */
  readonly foreground: string;
  /** Cor fixa do fundo (`#FFFFFF`) para leitura confiável em modo escuro. */
  readonly background: string;
}

/**
 * Gera os dados geométricos para renderizar o QR Code em `<svg>` local sem
 * frestas de subpixel (segmentos horizontais fundidos em um único `<path>`).
 */
export function renderQrSvgData(text: string, quietZone = QR_QUIET_ZONE): QrSvgData {
  const matrix = generateQrMatrix(text);
  const moduleCount = matrix.length;
  const viewBoxSize = moduleCount + quietZone * 2;

  const commands: string[] = [];
  for (let r = 0; r < moduleCount; r++) {
    let c = 0;
    while (c < moduleCount) {
      if (!matrix[r][c]) {
        c++;
        continue;
      }
      const start = c;
      while (c < moduleCount && matrix[r][c]) {
        c++;
      }
      const width = c - start;
      commands.push(`M${start + quietZone} ${r + quietZone}h${width}v1h-${width}z`);
    }
  }

  return {
    moduleCount,
    quietZone,
    viewBoxSize,
    viewBox: `0 0 ${viewBoxSize} ${viewBoxSize}`,
    pathData: commands.join(""),
    foreground: QR_FOREGROUND,
    background: QR_BACKGROUND,
  };
}
