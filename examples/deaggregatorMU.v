// Generator : SpinalHDL v1.15.1    git head : 29acb00d94a438b959655fc7db981ac734c2d27c
// Component : deaggregatorMU

`timescale 1ns/1ps

module deaggregatorMU (
  input  wire          macCoreRxClk,
  input  wire          macCoreClkHardRst_n,
  input  wire          macCoreClkSoftRst_n,
  input  wire          contextInit_p,
  input  wire          contextLoad_p,
  input  wire          coreEnable,
  output wire          coreBusy,
  output wire          coreHalt_p,
  output wire          coreDone_p,
  input  wire          coreAbort,
  input  wire          macPhyIfRxEnd,
  input  wire          macPhyIfRxErr,
  input  wire          macPhyIfOverflowErr,
  output wire          rxVector1Valid_p,
  output wire          deaggregatorMUCsIsIdle,
  output wire          ampduCorrectRcved_p,
  output wire          ampduIncorrectRcved_p,
  output wire          rxSMPDU,
  output wire [7:0]    incorrectDelCnt,
  input  wire          correctRcved_p,
  output wire [6:0]    rxMCS,
  output wire [2:0]    rxNss,
  output wire          rxFecCoding,
  output wire [21:0]   rxHTLength,
  output wire [10:0]   rxStaId,
  output wire          rxDcm,
  output wire [7:0]    rxData,
  output wire          rxDataValid,
  input  wire          rxDataReady,
  input  wire          rxDataAlmReady,
  output wire          rxDataStart_p,
  output wire          rxDataEnd_p,
  output wire          rxDataError_p,
  output wire [13:0]   rxByteCnt,
  output wire [13:0]   rxMpduLength,
  output wire          rxNDP,
  output wire          correctDelimiter_p,
  output wire [7:0]    rxMPDUCnt,
  output wire [1:0]    rxAMPDUCnt,
  output wire [63:0]   rxVector1UserSpec,
  output wire          rxVector2Valid_p,
  output wire          rxEOFTag,
  input  wire [7:0]    macPhyIfRxFifoData,
  output wire          macPhyIfRxFifoReadEn,
  input  wire          macPhyIfRxFifoEmpty,
  input  wire          macPhyIfRxErr_p,
  output wire          rxDSSS,
  input  wire [21:0]   maxAllowedLength,
  input  wire [178:0]  contextIn,
  output wire [178:0]  contextOut,
  output wire [15:0]   debugPortDeaggregator,
  output wire [15:0]   debugPortDeaggregator2,
  output wire [3:0]    debugPortDeaggregatorFsm
);
  localparam DeaggregatorMUFsm_IDLE = 4'd0;
  localparam DeaggregatorMUFsm_READ_RX_VECTOR1 = 4'd1;
  localparam DeaggregatorMUFsm_VECTOR1_VALID = 4'd2;
  localparam DeaggregatorMUFsm_TRIG_RX_CTRL = 4'd3;
  localparam DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE = 4'd4;
  localparam DeaggregatorMUFsm_RX_AMPDU_DELIM = 4'd5;
  localparam DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE = 4'd6;
  localparam DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID = 4'd7;
  localparam DeaggregatorMUFsm_READ_MP_FIFO = 4'd8;
  localparam DeaggregatorMUFsm_READ_MP_FIFO_PAUSE = 4'd9;
  localparam DeaggregatorMUFsm_VECTOR2_VALID = 4'd11;
  localparam DeaggregatorMUFsm_RX_ERROR = 4'd13;
  localparam DeaggregatorMUFsm_RX_DONE = 4'd14;

  wire       [2:0]    _zz__zz_when_deaggregatorMU_l374;
  wire       [7:0]    _zz_rxMCS_1;
  wire       [7:0]    _zz_rxHTLength;
  wire       [7:0]    _zz_rxStaId;
  wire       [3:0]    _zz_correctDelimiter_p_5;
  wire       [7:0]    _zz_correctDelimiter_p_6;
  wire       [0:0]    _zz_contextOut_9;
  wire       [66:0]   _zz_contextOut_10;
  wire       [4:0]    _zz_debugPortDeaggregator;
  wire       [0:0]    _zz_debugPortDeaggregator_1;
  wire                _zz_1;
  wire       [3:0]    _zz_coreBusy;
  wire       [3:0]    _zz_coreBusy_1;
  reg        [3:0]    _zz_coreBusy_2;
  reg        [3:0]    _zz_coreHalt_p;
  reg        [13:0]   _zz_rxByteCnt;
  reg                 _zz_rxDataEnd_p;
  wire       [13:0]   _zz_when_deaggregatorMU_l377;
  reg                 _zz_macPhyIfRxFifoReadEn;
  reg        [63:0]   _zz_rxMCS;
  reg        [13:0]   _zz_rxMpduLength;
  reg        [21:0]   _zz_correctDelimiter_p;
  reg                 _zz_contextOut;
  reg                 _zz_correctDelimiter_p_1;
  reg        [1:0]    _zz_correctDelimiter_p_2;
  reg        [7:0]    _zz_contextOut_1;
  reg                 _zz_contextOut_2;
  reg                 _zz_ampduCorrectRcved_p;
  reg                 _zz_ampduIncorrectRcved_p;
  reg                 _zz_rxSMPDU;
  reg                 _zz_contextOut_3;
  reg                 _zz_rxEOFTag;
  reg                 _zz_rxVector1Valid_p;
  reg        [7:0]    _zz_rxMPDUCnt;
  reg        [1:0]    _zz_rxAMPDUCnt;
  reg                 _zz_contextOut_4;
  reg        [7:0]    _zz_incorrectDelCnt;
  reg                 _zz_contextOut_5;
  reg        [7:0]    _zz_rxData;
  reg        [7:0]    _zz_contextOut_6;
  reg        [7:0]    _zz_contextOut_7;
  reg        [1:0]    _zz_macPhyIfRxFifoReadEn_1;
  wire                _zz_rxDataValid;
  wire                _zz_macPhyIfRxFifoReadEn_2;
  wire                _zz_correctDelimiter_p_3;
  wire                _zz_when_deaggregatorMU_l687;
  wire                when_deaggregatorMU_l259;
  wire                when_deaggregatorMU_l275;
  wire                when_deaggregatorMU_l285;
  wire                when_deaggregatorMU_l287;
  wire                when_deaggregatorMU_l320;
  wire                when_deaggregatorMU_l322;
  wire                when_deaggregatorMU_l324;
  wire                when_deaggregatorMU_l261;
  wire                when_deaggregatorMU_l362;
  wire                when_deaggregatorMU_l367;
  wire                when_deaggregatorMU_l372;
  wire       [13:0]   _zz_when_deaggregatorMU_l374;
  wire                when_deaggregatorMU_l374;
  wire                when_deaggregatorMU_l377;
  wire                when_deaggregatorMU_l385;
  wire                when_deaggregatorMU_l386;
  wire                when_deaggregatorMU_l389;
  wire                when_deaggregatorMU_l391;
  wire                when_deaggregatorMU_l418;
  wire                when_deaggregatorMU_l420;
  wire                when_deaggregatorMU_l425;
  wire       [2:0]    switch_deaggregatorMU_l426;
  wire       [7:0]    _zz_rxNss;
  wire                when_deaggregatorMU_l491;
  wire                when_deaggregatorMU_l494;
  wire                when_deaggregatorMU_l503;
  wire                when_deaggregatorMU_l505;
  wire                when_deaggregatorMU_l510;
  wire                when_deaggregatorMU_l513;
  wire                when_deaggregatorMU_l519;
  wire       [21:0]   _zz_correctDelimiter_p_4;
  wire                when_deaggregatorMU_l557;
  wire                when_deaggregatorMU_l559;
  wire                when_deaggregatorMU_l568;
  wire                when_deaggregatorMU_l570;
  wire                when_deaggregatorMU_l587;
  wire                when_deaggregatorMU_l599;
  wire                when_deaggregatorMU_l608;
  wire                when_deaggregatorMU_l611;
  wire                when_deaggregatorMU_l602;
  wire                when_deaggregatorMU_l604;
  wire                when_deaggregatorMU_l627;
  wire                when_deaggregatorMU_l636;
  wire                when_deaggregatorMU_l643;
  wire                when_deaggregatorMU_l647;
  wire                when_deaggregatorMU_l653;
  wire                when_deaggregatorMU_l660;
  wire                when_deaggregatorMU_l662;
  wire                when_deaggregatorMU_l659;
  wire       [3:0]    _zz_2;
  wire                when_deaggregatorMU_l687;
  wire                when_deaggregatorMU_l691;
  wire       [3:0]    _zz_contextOut_8;
  `ifndef SYNTHESIS
  reg [159:0] _zz_coreBusy_string;
  reg [159:0] _zz_coreBusy_1_string;
  reg [159:0] _zz_coreBusy_2_string;
  reg [159:0] _zz_coreHalt_p_string;
  reg [159:0] _zz_contextOut_8_string;
  `endif


  assign _zz__zz_when_deaggregatorMU_l374 = 3'b111;
  assign _zz_rxMCS_1 = _zz_rxMCS[7 : 0];
  assign _zz_rxHTLength = _zz_rxMCS[39 : 32];
  assign _zz_rxStaId = _zz_rxMCS[63 : 56];
  assign _zz_correctDelimiter_p_5 = DeaggregatorMUFsm_RX_AMPDU_DELIM;
  assign _zz_correctDelimiter_p_6 = 8'h4e;
  assign _zz_contextOut_9 = _zz_correctDelimiter_p_1;
  assign _zz_contextOut_10 = {_zz_correctDelimiter_p,_zz_contextOut,_zz_rxMPDUCnt,_zz_contextOut_4,_zz_incorrectDelCnt,_zz_contextOut_5,_zz_rxData,_zz_contextOut_6,_zz_contextOut_7,_zz_macPhyIfRxFifoReadEn_1};
  assign _zz_debugPortDeaggregator = {((_zz_coreBusy_2 == DeaggregatorMUFsm_VECTOR1_VALID) && (maxAllowedLength < rxHTLength)),1'b0,1'b0,1'b1,macPhyIfRxFifoEmpty};
  assign _zz_debugPortDeaggregator_1 = macPhyIfRxFifoReadEn;
  `ifndef SYNTHESIS
  always @(*) begin
    case(_zz_coreBusy)
      DeaggregatorMUFsm_IDLE : _zz_coreBusy_string = "IDLE                ";
      DeaggregatorMUFsm_READ_RX_VECTOR1 : _zz_coreBusy_string = "READ_RX_VECTOR1     ";
      DeaggregatorMUFsm_VECTOR1_VALID : _zz_coreBusy_string = "VECTOR1_VALID       ";
      DeaggregatorMUFsm_TRIG_RX_CTRL : _zz_coreBusy_string = "TRIG_RX_CTRL        ";
      DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE : _zz_coreBusy_string = "TRIG_RX_CTRL_PAUSE  ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM : _zz_coreBusy_string = "RX_AMPDU_DELIM      ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE : _zz_coreBusy_string = "RX_AMPDU_DELIM_PAUSE";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID : _zz_coreBusy_string = "RX_AMPDU_DELIM_VALID";
      DeaggregatorMUFsm_READ_MP_FIFO : _zz_coreBusy_string = "READ_MP_FIFO        ";
      DeaggregatorMUFsm_READ_MP_FIFO_PAUSE : _zz_coreBusy_string = "READ_MP_FIFO_PAUSE  ";
      DeaggregatorMUFsm_VECTOR2_VALID : _zz_coreBusy_string = "VECTOR2_VALID       ";
      DeaggregatorMUFsm_RX_ERROR : _zz_coreBusy_string = "RX_ERROR            ";
      DeaggregatorMUFsm_RX_DONE : _zz_coreBusy_string = "RX_DONE             ";
      default : _zz_coreBusy_string = "????????????????????";
    endcase
  end
  always @(*) begin
    case(_zz_coreBusy_1)
      DeaggregatorMUFsm_IDLE : _zz_coreBusy_1_string = "IDLE                ";
      DeaggregatorMUFsm_READ_RX_VECTOR1 : _zz_coreBusy_1_string = "READ_RX_VECTOR1     ";
      DeaggregatorMUFsm_VECTOR1_VALID : _zz_coreBusy_1_string = "VECTOR1_VALID       ";
      DeaggregatorMUFsm_TRIG_RX_CTRL : _zz_coreBusy_1_string = "TRIG_RX_CTRL        ";
      DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE : _zz_coreBusy_1_string = "TRIG_RX_CTRL_PAUSE  ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM : _zz_coreBusy_1_string = "RX_AMPDU_DELIM      ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE : _zz_coreBusy_1_string = "RX_AMPDU_DELIM_PAUSE";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID : _zz_coreBusy_1_string = "RX_AMPDU_DELIM_VALID";
      DeaggregatorMUFsm_READ_MP_FIFO : _zz_coreBusy_1_string = "READ_MP_FIFO        ";
      DeaggregatorMUFsm_READ_MP_FIFO_PAUSE : _zz_coreBusy_1_string = "READ_MP_FIFO_PAUSE  ";
      DeaggregatorMUFsm_VECTOR2_VALID : _zz_coreBusy_1_string = "VECTOR2_VALID       ";
      DeaggregatorMUFsm_RX_ERROR : _zz_coreBusy_1_string = "RX_ERROR            ";
      DeaggregatorMUFsm_RX_DONE : _zz_coreBusy_1_string = "RX_DONE             ";
      default : _zz_coreBusy_1_string = "????????????????????";
    endcase
  end
  always @(*) begin
    case(_zz_coreBusy_2)
      DeaggregatorMUFsm_IDLE : _zz_coreBusy_2_string = "IDLE                ";
      DeaggregatorMUFsm_READ_RX_VECTOR1 : _zz_coreBusy_2_string = "READ_RX_VECTOR1     ";
      DeaggregatorMUFsm_VECTOR1_VALID : _zz_coreBusy_2_string = "VECTOR1_VALID       ";
      DeaggregatorMUFsm_TRIG_RX_CTRL : _zz_coreBusy_2_string = "TRIG_RX_CTRL        ";
      DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE : _zz_coreBusy_2_string = "TRIG_RX_CTRL_PAUSE  ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM : _zz_coreBusy_2_string = "RX_AMPDU_DELIM      ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE : _zz_coreBusy_2_string = "RX_AMPDU_DELIM_PAUSE";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID : _zz_coreBusy_2_string = "RX_AMPDU_DELIM_VALID";
      DeaggregatorMUFsm_READ_MP_FIFO : _zz_coreBusy_2_string = "READ_MP_FIFO        ";
      DeaggregatorMUFsm_READ_MP_FIFO_PAUSE : _zz_coreBusy_2_string = "READ_MP_FIFO_PAUSE  ";
      DeaggregatorMUFsm_VECTOR2_VALID : _zz_coreBusy_2_string = "VECTOR2_VALID       ";
      DeaggregatorMUFsm_RX_ERROR : _zz_coreBusy_2_string = "RX_ERROR            ";
      DeaggregatorMUFsm_RX_DONE : _zz_coreBusy_2_string = "RX_DONE             ";
      default : _zz_coreBusy_2_string = "????????????????????";
    endcase
  end
  always @(*) begin
    case(_zz_coreHalt_p)
      DeaggregatorMUFsm_IDLE : _zz_coreHalt_p_string = "IDLE                ";
      DeaggregatorMUFsm_READ_RX_VECTOR1 : _zz_coreHalt_p_string = "READ_RX_VECTOR1     ";
      DeaggregatorMUFsm_VECTOR1_VALID : _zz_coreHalt_p_string = "VECTOR1_VALID       ";
      DeaggregatorMUFsm_TRIG_RX_CTRL : _zz_coreHalt_p_string = "TRIG_RX_CTRL        ";
      DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE : _zz_coreHalt_p_string = "TRIG_RX_CTRL_PAUSE  ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM : _zz_coreHalt_p_string = "RX_AMPDU_DELIM      ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE : _zz_coreHalt_p_string = "RX_AMPDU_DELIM_PAUSE";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID : _zz_coreHalt_p_string = "RX_AMPDU_DELIM_VALID";
      DeaggregatorMUFsm_READ_MP_FIFO : _zz_coreHalt_p_string = "READ_MP_FIFO        ";
      DeaggregatorMUFsm_READ_MP_FIFO_PAUSE : _zz_coreHalt_p_string = "READ_MP_FIFO_PAUSE  ";
      DeaggregatorMUFsm_VECTOR2_VALID : _zz_coreHalt_p_string = "VECTOR2_VALID       ";
      DeaggregatorMUFsm_RX_ERROR : _zz_coreHalt_p_string = "RX_ERROR            ";
      DeaggregatorMUFsm_RX_DONE : _zz_coreHalt_p_string = "RX_DONE             ";
      default : _zz_coreHalt_p_string = "????????????????????";
    endcase
  end
  always @(*) begin
    case(_zz_contextOut_8)
      DeaggregatorMUFsm_IDLE : _zz_contextOut_8_string = "IDLE                ";
      DeaggregatorMUFsm_READ_RX_VECTOR1 : _zz_contextOut_8_string = "READ_RX_VECTOR1     ";
      DeaggregatorMUFsm_VECTOR1_VALID : _zz_contextOut_8_string = "VECTOR1_VALID       ";
      DeaggregatorMUFsm_TRIG_RX_CTRL : _zz_contextOut_8_string = "TRIG_RX_CTRL        ";
      DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE : _zz_contextOut_8_string = "TRIG_RX_CTRL_PAUSE  ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM : _zz_contextOut_8_string = "RX_AMPDU_DELIM      ";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE : _zz_contextOut_8_string = "RX_AMPDU_DELIM_PAUSE";
      DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID : _zz_contextOut_8_string = "RX_AMPDU_DELIM_VALID";
      DeaggregatorMUFsm_READ_MP_FIFO : _zz_contextOut_8_string = "READ_MP_FIFO        ";
      DeaggregatorMUFsm_READ_MP_FIFO_PAUSE : _zz_contextOut_8_string = "READ_MP_FIFO_PAUSE  ";
      DeaggregatorMUFsm_VECTOR2_VALID : _zz_contextOut_8_string = "VECTOR2_VALID       ";
      DeaggregatorMUFsm_RX_ERROR : _zz_contextOut_8_string = "RX_ERROR            ";
      DeaggregatorMUFsm_RX_DONE : _zz_contextOut_8_string = "RX_DONE             ";
      default : _zz_contextOut_8_string = "????????????????????";
    endcase
  end
  `endif

  assign _zz_1 = ((! macCoreClkSoftRst_n) || contextInit_p);
  assign _zz_coreBusy_1 = contextIn[178 : 175];
  assign _zz_coreBusy = _zz_coreBusy_1;
  assign _zz_when_deaggregatorMU_l377 = (_zz_rxByteCnt + 14'h0001);
  assign _zz_rxDataValid = (_zz_macPhyIfRxFifoReadEn_1 == 2'b00);
  assign _zz_macPhyIfRxFifoReadEn_2 = (_zz_macPhyIfRxFifoReadEn_1 == 2'b11);
  assign _zz_when_deaggregatorMU_l687 = ((! _zz_macPhyIfRxFifoReadEn_2) && _zz_macPhyIfRxFifoReadEn);
  assign rxVector1Valid_p = _zz_rxVector1Valid_p;
  assign ampduCorrectRcved_p = _zz_ampduCorrectRcved_p;
  assign ampduIncorrectRcved_p = _zz_ampduIncorrectRcved_p;
  assign rxSMPDU = _zz_rxSMPDU;
  assign incorrectDelCnt = _zz_incorrectDelCnt;
  assign rxByteCnt = _zz_rxByteCnt;
  assign rxMPDUCnt = _zz_rxMPDUCnt;
  assign rxAMPDUCnt = _zz_rxAMPDUCnt;
  assign rxVector1UserSpec = _zz_rxMCS;
  assign rxEOFTag = _zz_rxEOFTag;
  assign coreBusy = (! ((((_zz_coreBusy_2 == DeaggregatorMUFsm_IDLE) || (_zz_coreBusy_2 == DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE)) || (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE)) || (_zz_coreBusy_2 == DeaggregatorMUFsm_READ_MP_FIFO_PAUSE)));
  assign coreHalt_p = (coreBusy && ((((_zz_coreHalt_p == DeaggregatorMUFsm_IDLE) || (_zz_coreHalt_p == DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE)) || (_zz_coreHalt_p == DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE)) || (_zz_coreHalt_p == DeaggregatorMUFsm_READ_MP_FIFO_PAUSE)));
  assign coreDone_p = (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_DONE);
  assign deaggregatorMUCsIsIdle = (_zz_coreBusy_2 == DeaggregatorMUFsm_IDLE);
  assign when_deaggregatorMU_l259 = (((_zz_coreBusy_2 != DeaggregatorMUFsm_RX_DONE) && coreBusy) && coreAbort);
  always @(*) begin
    if(when_deaggregatorMU_l259) begin
      _zz_coreHalt_p = DeaggregatorMUFsm_RX_DONE;
    end else begin
      if(when_deaggregatorMU_l261) begin
        _zz_coreHalt_p = DeaggregatorMUFsm_RX_DONE;
      end else begin
        if(((((((((coreBusy && (_zz_coreBusy_2 != DeaggregatorMUFsm_IDLE)) && (_zz_coreBusy_2 != DeaggregatorMUFsm_VECTOR2_VALID)) && (_zz_coreBusy_2 != DeaggregatorMUFsm_RX_ERROR)) && (_zz_coreBusy_2 != DeaggregatorMUFsm_RX_DONE)) && macPhyIfRxFifoEmpty) && macPhyIfRxEnd) && _zz_rxDataValid) && (! _zz_when_deaggregatorMU_l687))) begin
          _zz_coreHalt_p = DeaggregatorMUFsm_RX_ERROR;
        end else begin
          case(_zz_coreBusy_2)
            DeaggregatorMUFsm_IDLE : begin
              if(coreEnable) begin
                _zz_coreHalt_p = DeaggregatorMUFsm_READ_RX_VECTOR1;
              end else begin
                _zz_coreHalt_p = DeaggregatorMUFsm_IDLE;
              end
            end
            DeaggregatorMUFsm_READ_RX_VECTOR1 : begin
              if(when_deaggregatorMU_l275) begin
                _zz_coreHalt_p = DeaggregatorMUFsm_VECTOR1_VALID;
              end else begin
                _zz_coreHalt_p = DeaggregatorMUFsm_READ_RX_VECTOR1;
              end
            end
            DeaggregatorMUFsm_VECTOR1_VALID : begin
              _zz_coreHalt_p = DeaggregatorMUFsm_RX_AMPDU_DELIM;
            end
            DeaggregatorMUFsm_RX_AMPDU_DELIM : begin
              if(when_deaggregatorMU_l285) begin
                _zz_coreHalt_p = DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE;
              end else begin
                if(when_deaggregatorMU_l287) begin
                  _zz_coreHalt_p = DeaggregatorMUFsm_VECTOR2_VALID;
                end else begin
                  if(correctDelimiter_p) begin
                    _zz_coreHalt_p = DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID;
                  end else begin
                    _zz_coreHalt_p = DeaggregatorMUFsm_RX_AMPDU_DELIM;
                  end
                end
              end
            end
            DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE : begin
              if(coreEnable) begin
                _zz_coreHalt_p = DeaggregatorMUFsm_RX_AMPDU_DELIM;
              end else begin
                _zz_coreHalt_p = DeaggregatorMUFsm_RX_AMPDU_DELIM_PAUSE;
              end
            end
            DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID : begin
              _zz_coreHalt_p = DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE;
            end
            DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE : begin
              if(coreEnable) begin
                _zz_coreHalt_p = DeaggregatorMUFsm_TRIG_RX_CTRL;
              end else begin
                _zz_coreHalt_p = DeaggregatorMUFsm_TRIG_RX_CTRL_PAUSE;
              end
            end
            DeaggregatorMUFsm_TRIG_RX_CTRL : begin
              _zz_coreHalt_p = DeaggregatorMUFsm_READ_MP_FIFO;
            end
            DeaggregatorMUFsm_READ_MP_FIFO : begin
              if(when_deaggregatorMU_l320) begin
                _zz_coreHalt_p = DeaggregatorMUFsm_READ_MP_FIFO_PAUSE;
              end else begin
                if(when_deaggregatorMU_l322) begin
                  _zz_coreHalt_p = DeaggregatorMUFsm_RX_AMPDU_DELIM;
                end else begin
                  if(when_deaggregatorMU_l324) begin
                    _zz_coreHalt_p = DeaggregatorMUFsm_VECTOR2_VALID;
                  end else begin
                    _zz_coreHalt_p = DeaggregatorMUFsm_READ_MP_FIFO;
                  end
                end
              end
            end
            DeaggregatorMUFsm_READ_MP_FIFO_PAUSE : begin
              if(coreEnable) begin
                _zz_coreHalt_p = DeaggregatorMUFsm_READ_MP_FIFO;
              end else begin
                _zz_coreHalt_p = DeaggregatorMUFsm_READ_MP_FIFO_PAUSE;
              end
            end
            DeaggregatorMUFsm_VECTOR2_VALID : begin
              _zz_coreHalt_p = DeaggregatorMUFsm_RX_DONE;
            end
            DeaggregatorMUFsm_RX_ERROR : begin
              _zz_coreHalt_p = DeaggregatorMUFsm_RX_DONE;
            end
            default : begin
              _zz_coreHalt_p = DeaggregatorMUFsm_IDLE;
            end
          endcase
        end
      end
    end
  end

  assign when_deaggregatorMU_l275 = (_zz_rxDataEnd_p && _zz_correctDelimiter_p_3);
  assign when_deaggregatorMU_l285 = ((((! coreEnable) && (! macPhyIfRxFifoReadEn)) && macPhyIfRxFifoEmpty) && _zz_rxDataValid);
  assign when_deaggregatorMU_l287 = (_zz_correctDelimiter_p_3 && _zz_contextOut);
  assign when_deaggregatorMU_l320 = (((! coreEnable) && (! macPhyIfRxFifoReadEn)) && ((macPhyIfRxFifoEmpty && _zz_rxDataValid) || ((! rxDataReady) && (! rxDataAlmReady))));
  assign when_deaggregatorMU_l322 = (((rxDataValid && rxDataReady) && _zz_rxDataEnd_p) && (! _zz_contextOut));
  assign when_deaggregatorMU_l324 = ((rxDataValid && rxDataReady) && _zz_contextOut);
  assign when_deaggregatorMU_l261 = (((_zz_coreBusy_2 != DeaggregatorMUFsm_RX_DONE) && coreBusy) && (macPhyIfRxErr || macPhyIfOverflowErr));
  assign when_deaggregatorMU_l362 = ((_zz_coreBusy_2 == DeaggregatorMUFsm_IDLE) || (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_DONE));
  assign when_deaggregatorMU_l367 = ((_zz_coreBusy_2 == DeaggregatorMUFsm_TRIG_RX_CTRL) && (_zz_rxMpduLength != 14'h0));
  assign when_deaggregatorMU_l372 = (_zz_correctDelimiter_p_3 && (_zz_coreBusy_2 == DeaggregatorMUFsm_READ_RX_VECTOR1));
  assign _zz_when_deaggregatorMU_l374 = {11'd0, _zz__zz_when_deaggregatorMU_l374};
  assign when_deaggregatorMU_l374 = (_zz_rxByteCnt != _zz_when_deaggregatorMU_l374);
  assign when_deaggregatorMU_l377 = (_zz_when_deaggregatorMU_l377 == _zz_when_deaggregatorMU_l374);
  assign when_deaggregatorMU_l385 = ((rxDataValid && rxDataReady) && (_zz_coreBusy_2 == DeaggregatorMUFsm_READ_MP_FIFO));
  assign when_deaggregatorMU_l386 = ((_zz_rxByteCnt != 14'h0) && (! (_zz_rxDataEnd_p || _zz_contextOut)));
  assign when_deaggregatorMU_l389 = (_zz_rxByteCnt == 14'h0001);
  assign when_deaggregatorMU_l391 = (_zz_rxDataEnd_p || _zz_contextOut);
  assign when_deaggregatorMU_l418 = (((_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM) && _zz_correctDelimiter_p_3) && (_zz_correctDelimiter_p_2 == 2'b00));
  assign when_deaggregatorMU_l420 = (((_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM) && _zz_correctDelimiter_p_3) && (_zz_correctDelimiter_p_2 == 2'b01));
  assign when_deaggregatorMU_l425 = (_zz_correctDelimiter_p_3 && (_zz_coreBusy_2 == DeaggregatorMUFsm_READ_RX_VECTOR1));
  assign switch_deaggregatorMU_l426 = _zz_rxByteCnt[2 : 0];
  assign _zz_rxNss = _zz_rxMCS[15 : 8];
  assign rxMCS = {3'b000,_zz_rxMCS_1[3 : 0]};
  assign rxDcm = _zz_rxNss[3];
  assign rxNss = _zz_rxNss[6 : 4];
  assign rxFecCoding = _zz_rxNss[7];
  assign rxHTLength = {_zz_rxHTLength[5 : 0],_zz_rxMCS[31 : 24],_zz_rxMCS[23 : 16]};
  assign rxStaId = {_zz_rxStaId[2 : 0],_zz_rxMCS[55 : 48]};
  assign rxDSSS = 1'b0;
  assign rxMpduLength = _zz_rxMpduLength;
  assign rxNDP = 1'b0;
  assign rxDataStart_p = (((_zz_coreBusy_2 == DeaggregatorMUFsm_TRIG_RX_CTRL) && (! macPhyIfRxErr_p)) && (! macPhyIfRxErr));
  assign rxDataEnd_p = ((((_zz_coreBusy_2 == DeaggregatorMUFsm_READ_MP_FIFO) && rxDataValid) && rxDataReady) && _zz_rxDataEnd_p);
  assign rxDataError_p = (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_ERROR);
  assign rxVector2Valid_p = (_zz_coreBusy_2 == DeaggregatorMUFsm_VECTOR2_VALID);
  assign rxData = _zz_rxData;
  assign rxDataValid = ((! _zz_rxDataValid) && (_zz_coreBusy_2 == DeaggregatorMUFsm_READ_MP_FIFO));
  assign macPhyIfRxFifoReadEn = ((((_zz_coreBusy_2 == DeaggregatorMUFsm_READ_RX_VECTOR1) || (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM)) || (_zz_coreBusy_2 == DeaggregatorMUFsm_READ_MP_FIFO)) && (! ((macPhyIfRxFifoEmpty || (_zz_macPhyIfRxFifoReadEn_1[1] && _zz_macPhyIfRxFifoReadEn)) || _zz_macPhyIfRxFifoReadEn_2)));
  assign when_deaggregatorMU_l491 = (_zz_coreBusy_2 == DeaggregatorMUFsm_VECTOR2_VALID);
  assign when_deaggregatorMU_l494 = (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_ERROR);
  assign when_deaggregatorMU_l503 = (((_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM) && (_zz_correctDelimiter_p_2 == 2'b00)) && _zz_correctDelimiter_p_3);
  assign when_deaggregatorMU_l505 = ((_zz_coreBusy_2 != DeaggregatorMUFsm_IDLE) && (_zz_coreHalt_p == DeaggregatorMUFsm_IDLE));
  assign when_deaggregatorMU_l510 = (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID);
  assign when_deaggregatorMU_l513 = (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_DONE);
  assign when_deaggregatorMU_l519 = ((_zz_coreBusy_2 == DeaggregatorMUFsm_IDLE) || (_zz_coreBusy_2 == DeaggregatorMUFsm_VECTOR2_VALID));
  assign _zz_correctDelimiter_p_4 = {8'd0, _zz_rxMpduLength};
  assign correctDelimiter_p = (((((((((_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM) && ((_zz_coreBusy_2 == _zz_correctDelimiter_p_5) && (_zz_rxData == _zz_correctDelimiter_p_6))) && (_zz_correctDelimiter_p_2 == 2'b11)) && _zz_correctDelimiter_p_1) && _zz_correctDelimiter_p_3) && (14'h0008 <= _zz_rxMpduLength)) && (_zz_correctDelimiter_p_4 <= _zz_correctDelimiter_p)) && (_zz_correctDelimiter_p_4 < rxHTLength)) && (_zz_correctDelimiter_p_4 <= maxAllowedLength));
  assign when_deaggregatorMU_l557 = ((_zz_coreBusy_2 == DeaggregatorMUFsm_IDLE) || ((_zz_correctDelimiter_p_2 == 2'b11) && _zz_correctDelimiter_p_3));
  assign when_deaggregatorMU_l559 = (((_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM) || (_zz_coreBusy_2 == DeaggregatorMUFsm_READ_MP_FIFO)) && _zz_correctDelimiter_p_3);
  assign when_deaggregatorMU_l568 = ((_zz_coreBusy_2 == DeaggregatorMUFsm_IDLE) || ((_zz_correctDelimiter_p_2 == 2'b11) && _zz_correctDelimiter_p_3));
  assign when_deaggregatorMU_l570 = (((_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM) && _zz_correctDelimiter_p_3) && (_zz_correctDelimiter_p_2 < 2'b10));
  assign when_deaggregatorMU_l587 = (_zz_correctDelimiter_p_3 && (_zz_correctDelimiter_p_2 == 2'b10));
  assign when_deaggregatorMU_l599 = ((_zz_coreBusy_2 == DeaggregatorMUFsm_IDLE) || (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_DONE));
  assign when_deaggregatorMU_l608 = (_zz_correctDelimiter_p != 22'h0);
  assign when_deaggregatorMU_l611 = (_zz_correctDelimiter_p == 22'h000001);
  assign when_deaggregatorMU_l602 = (_zz_coreBusy_2 == DeaggregatorMUFsm_VECTOR1_VALID);
  assign when_deaggregatorMU_l604 = ((_zz_correctDelimiter_p_3 && (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM)) || ((rxDataValid && rxDataReady) && (_zz_coreBusy_2 == DeaggregatorMUFsm_READ_MP_FIFO)));
  assign when_deaggregatorMU_l627 = (_zz_rxVector1Valid_p || contextInit_p);
  assign when_deaggregatorMU_l636 = (! macCoreClkSoftRst_n);
  assign when_deaggregatorMU_l643 = ((_zz_coreBusy_2 != DeaggregatorMUFsm_RX_AMPDU_DELIM) || contextInit_p);
  assign when_deaggregatorMU_l647 = (_zz_correctDelimiter_p_3 && (_zz_correctDelimiter_p_2 == 2'b00));
  assign when_deaggregatorMU_l653 = ((_zz_coreBusy_2 == DeaggregatorMUFsm_IDLE) || contextInit_p);
  assign when_deaggregatorMU_l660 = (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM_VALID);
  assign when_deaggregatorMU_l662 = (((! _zz_contextOut_5) && (_zz_rxMpduLength != 14'h0)) && (_zz_correctDelimiter_p_2 == 2'b11));
  assign when_deaggregatorMU_l659 = (_zz_contextOut_4 && _zz_correctDelimiter_p_3);
  assign _zz_correctDelimiter_p_3 = ((! _zz_rxDataValid) && (((_zz_coreBusy_2 == DeaggregatorMUFsm_READ_RX_VECTOR1) || (((_zz_coreBusy_2 == DeaggregatorMUFsm_READ_MP_FIFO) && rxDataValid) && rxDataReady)) || (_zz_coreBusy_2 == DeaggregatorMUFsm_RX_AMPDU_DELIM)));
  assign _zz_2 = ({3'd0,1'b1} <<< _zz_macPhyIfRxFifoReadEn_1);
  assign when_deaggregatorMU_l687 = ((_zz_correctDelimiter_p_3 && _zz_when_deaggregatorMU_l687) && (_zz_macPhyIfRxFifoReadEn_1 == 2'b01));
  assign when_deaggregatorMU_l691 = ((_zz_correctDelimiter_p_3 && _zz_when_deaggregatorMU_l687) && (_zz_macPhyIfRxFifoReadEn_1 == 2'b10));
  assign _zz_contextOut_8 = _zz_coreBusy_2;
  assign contextOut = {_zz_contextOut_8,_zz_rxByteCnt,_zz_rxDataEnd_p,_zz_rxMCS,_zz_rxMpduLength,_zz_contextOut_2,_zz_rxSMPDU,_zz_contextOut_3,_zz_rxEOFTag,_zz_correctDelimiter_p_2,_zz_contextOut_1,_zz_contextOut_9,_zz_correctDelimiter_p,_zz_contextOut,_zz_rxMPDUCnt,_zz_contextOut_4,_zz_incorrectDelCnt,_zz_contextOut_5,_zz_rxData,_zz_contextOut_6,_zz_contextOut_7,_zz_macPhyIfRxFifoReadEn_1};
  assign debugPortDeaggregator = {((_zz_coreBusy_2 == DeaggregatorMUFsm_VECTOR1_VALID) && (maxAllowedLength < rxHTLength)),1'b0,1'b0,1'b1,macPhyIfRxFifoEmpty,_zz_debugPortDeaggregator_1,coreEnable,coreAbort,ampduCorrectRcved_p,ampduIncorrectRcved_p,correctRcved_p,rxDataReady,rxVector2Valid_p,rxDataError_p,rxDataEnd_p,rxDataStart_p};
  assign debugPortDeaggregator2 = {3'b000,rxNss,rxMCS[3 : 0],3'b000,1'b0,1'b1,1'b0};
  assign debugPortDeaggregatorFsm = _zz_coreBusy_2;
  always @(posedge macCoreRxClk or negedge macCoreClkHardRst_n) begin
    if(!macCoreClkHardRst_n) begin
      _zz_coreBusy_2 <= DeaggregatorMUFsm_IDLE;
      _zz_rxByteCnt <= 14'h0;
      _zz_rxDataEnd_p <= 1'b0;
      _zz_macPhyIfRxFifoReadEn <= 1'b0;
      _zz_rxMCS <= 64'h0;
      _zz_rxMpduLength <= 14'h0;
      _zz_correctDelimiter_p <= 22'h0;
      _zz_contextOut <= 1'b0;
      _zz_correctDelimiter_p_1 <= 1'b0;
      _zz_correctDelimiter_p_2 <= 2'b00;
      _zz_contextOut_1 <= 8'hff;
      _zz_contextOut_2 <= 1'b0;
      _zz_ampduCorrectRcved_p <= 1'b0;
      _zz_ampduIncorrectRcved_p <= 1'b0;
      _zz_rxSMPDU <= 1'b0;
      _zz_contextOut_3 <= 1'b0;
      _zz_rxEOFTag <= 1'b0;
      _zz_rxVector1Valid_p <= 1'b0;
      _zz_rxMPDUCnt <= 8'hff;
      _zz_rxAMPDUCnt <= 2'b00;
      _zz_contextOut_4 <= 1'b0;
      _zz_incorrectDelCnt <= 8'h0;
      _zz_contextOut_5 <= 1'b0;
      _zz_rxData <= 8'h0;
      _zz_contextOut_6 <= 8'h0;
      _zz_contextOut_7 <= 8'h0;
      _zz_macPhyIfRxFifoReadEn_1 <= 2'b00;
    end else begin
      if(_zz_1) begin
        _zz_coreBusy_2 <= DeaggregatorMUFsm_IDLE;
      end else begin
        if(contextLoad_p) begin
          _zz_coreBusy_2 <= _zz_coreBusy;
        end else begin
          _zz_coreBusy_2 <= _zz_coreHalt_p;
        end
      end
      if(_zz_1) begin
        _zz_rxByteCnt <= 14'h0;
        _zz_rxDataEnd_p <= 1'b0;
      end else begin
        if(contextLoad_p) begin
          _zz_rxByteCnt <= contextIn[174 : 161];
          _zz_rxDataEnd_p <= contextIn[160];
        end else begin
          if(when_deaggregatorMU_l362) begin
            _zz_rxByteCnt <= 14'h0;
            _zz_rxDataEnd_p <= 1'b0;
          end else begin
            if(when_deaggregatorMU_l367) begin
              _zz_rxByteCnt <= (_zz_rxMpduLength - 14'h0001);
            end
            if(when_deaggregatorMU_l372) begin
              if(when_deaggregatorMU_l374) begin
                _zz_rxByteCnt <= _zz_when_deaggregatorMU_l377;
              end
              if(when_deaggregatorMU_l377) begin
                _zz_rxDataEnd_p <= 1'b1;
              end else begin
                if(_zz_rxDataEnd_p) begin
                  _zz_rxDataEnd_p <= 1'b0;
                end
              end
            end
            if(when_deaggregatorMU_l385) begin
              if(when_deaggregatorMU_l386) begin
                _zz_rxByteCnt <= (_zz_rxByteCnt - 14'h0001);
              end
              if(when_deaggregatorMU_l389) begin
                _zz_rxDataEnd_p <= 1'b1;
              end else begin
                if(when_deaggregatorMU_l391) begin
                  _zz_rxDataEnd_p <= 1'b0;
                end
              end
            end
          end
        end
      end
      if(_zz_1) begin
        _zz_macPhyIfRxFifoReadEn <= 1'b0;
      end else begin
        _zz_macPhyIfRxFifoReadEn <= macPhyIfRxFifoReadEn;
      end
      if(_zz_1) begin
        _zz_rxMCS <= 64'h0;
        _zz_rxMpduLength <= 14'h0;
      end else begin
        if(contextLoad_p) begin
          _zz_rxMCS <= contextIn[159 : 96];
          _zz_rxMpduLength <= contextIn[95 : 82];
        end else begin
          if(when_deaggregatorMU_l418) begin
            _zz_rxMpduLength <= {_zz_rxData[3 : 2],8'h0,_zz_rxData[7 : 4]};
          end else begin
            if(when_deaggregatorMU_l420) begin
              _zz_rxMpduLength[11 : 4] <= _zz_rxData;
            end
          end
          if(when_deaggregatorMU_l425) begin
            case(switch_deaggregatorMU_l426)
              3'b000 : begin
                _zz_rxMCS[7 : 0] <= _zz_rxData;
              end
              3'b001 : begin
                _zz_rxMCS[15 : 8] <= _zz_rxData;
              end
              3'b010 : begin
                _zz_rxMCS[23 : 16] <= _zz_rxData;
              end
              3'b011 : begin
                _zz_rxMCS[31 : 24] <= _zz_rxData;
              end
              3'b100 : begin
                _zz_rxMCS[39 : 32] <= _zz_rxData;
              end
              3'b101 : begin
                _zz_rxMCS[47 : 40] <= _zz_rxData;
              end
              3'b110 : begin
                _zz_rxMCS[55 : 48] <= _zz_rxData;
              end
              default : begin
                _zz_rxMCS[63 : 56] <= _zz_rxData;
              end
            endcase
          end
        end
      end
      if(_zz_1) begin
        _zz_contextOut_2 <= 1'b0;
        _zz_ampduIncorrectRcved_p <= 1'b0;
        _zz_ampduCorrectRcved_p <= 1'b0;
        _zz_rxSMPDU <= 1'b0;
        _zz_contextOut_3 <= 1'b0;
        _zz_rxEOFTag <= 1'b0;
      end else begin
        if(contextLoad_p) begin
          _zz_contextOut_2 <= contextIn[81];
          _zz_rxSMPDU <= contextIn[80];
          _zz_contextOut_3 <= contextIn[79];
          _zz_rxEOFTag <= contextIn[78];
        end else begin
          if(when_deaggregatorMU_l491) begin
            _zz_ampduIncorrectRcved_p <= (! (_zz_contextOut_2 || correctRcved_p));
            _zz_ampduCorrectRcved_p <= (_zz_contextOut_2 || correctRcved_p);
          end else begin
            if(when_deaggregatorMU_l494) begin
              _zz_ampduIncorrectRcved_p <= 1'b1;
              _zz_ampduCorrectRcved_p <= 1'b0;
            end else begin
              _zz_ampduIncorrectRcved_p <= 1'b0;
              _zz_ampduCorrectRcved_p <= 1'b0;
            end
          end
          if(when_deaggregatorMU_l503) begin
            _zz_rxEOFTag <= _zz_rxData[0];
          end else begin
            if(when_deaggregatorMU_l505) begin
              _zz_rxEOFTag <= 1'b0;
            end
          end
          if(when_deaggregatorMU_l510) begin
            _zz_contextOut_3 <= 1'b1;
            _zz_rxSMPDU <= ((! _zz_contextOut_3) && _zz_rxEOFTag);
          end else begin
            if(when_deaggregatorMU_l513) begin
              _zz_rxSMPDU <= 1'b0;
              _zz_contextOut_3 <= 1'b0;
            end
          end
          if(when_deaggregatorMU_l519) begin
            _zz_contextOut_2 <= 1'b0;
          end else begin
            if(correctRcved_p) begin
              _zz_contextOut_2 <= 1'b1;
            end
          end
        end
      end
      if(_zz_1) begin
        _zz_rxVector1Valid_p <= 1'b0;
      end else begin
        _zz_rxVector1Valid_p <= (_zz_coreBusy_2 == DeaggregatorMUFsm_VECTOR1_VALID);
      end
      if(_zz_1) begin
        _zz_correctDelimiter_p_2 <= 2'b00;
      end else begin
        if(contextLoad_p) begin
          _zz_correctDelimiter_p_2 <= contextIn[77 : 76];
        end else begin
          if(when_deaggregatorMU_l557) begin
            _zz_correctDelimiter_p_2 <= 2'b00;
          end else begin
            if(when_deaggregatorMU_l559) begin
              _zz_correctDelimiter_p_2 <= (_zz_correctDelimiter_p_2 + 2'b01);
            end
          end
        end
      end
      if(_zz_1) begin
        _zz_contextOut_1 <= 8'hff;
      end else begin
        if(contextLoad_p) begin
          _zz_contextOut_1 <= contextIn[75 : 68];
        end else begin
          if(when_deaggregatorMU_l568) begin
            _zz_contextOut_1 <= 8'hff;
          end else begin
            if(when_deaggregatorMU_l570) begin
              _zz_contextOut_1[0] <= (((((_zz_rxData[0] ^ _zz_rxData[1]) ^ _zz_rxData[7]) ^ _zz_contextOut_1[0]) ^ _zz_contextOut_1[6]) ^ _zz_contextOut_1[7]);
              _zz_contextOut_1[1] <= (((((_zz_rxData[1] ^ _zz_rxData[6]) ^ _zz_rxData[7]) ^ _zz_contextOut_1[0]) ^ _zz_contextOut_1[1]) ^ _zz_contextOut_1[6]);
              _zz_contextOut_1[2] <= (((((((_zz_rxData[1] ^ _zz_rxData[5]) ^ _zz_rxData[6]) ^ _zz_rxData[7]) ^ _zz_contextOut_1[0]) ^ _zz_contextOut_1[1]) ^ _zz_contextOut_1[2]) ^ _zz_contextOut_1[6]);
              _zz_contextOut_1[3] <= (((((((_zz_rxData[0] ^ _zz_rxData[4]) ^ _zz_rxData[5]) ^ _zz_rxData[6]) ^ _zz_contextOut_1[1]) ^ _zz_contextOut_1[2]) ^ _zz_contextOut_1[3]) ^ _zz_contextOut_1[7]);
              _zz_contextOut_1[4] <= (((((_zz_rxData[3] ^ _zz_rxData[4]) ^ _zz_rxData[5]) ^ _zz_contextOut_1[2]) ^ _zz_contextOut_1[3]) ^ _zz_contextOut_1[4]);
              _zz_contextOut_1[5] <= (((((_zz_rxData[2] ^ _zz_rxData[3]) ^ _zz_rxData[4]) ^ _zz_contextOut_1[3]) ^ _zz_contextOut_1[4]) ^ _zz_contextOut_1[5]);
              _zz_contextOut_1[6] <= (((((_zz_rxData[1] ^ _zz_rxData[2]) ^ _zz_rxData[3]) ^ _zz_contextOut_1[4]) ^ _zz_contextOut_1[5]) ^ _zz_contextOut_1[6]);
              _zz_contextOut_1[7] <= (((((_zz_rxData[0] ^ _zz_rxData[1]) ^ _zz_rxData[2]) ^ _zz_contextOut_1[5]) ^ _zz_contextOut_1[6]) ^ _zz_contextOut_1[7]);
            end
          end
        end
      end
      if(_zz_1) begin
        _zz_correctDelimiter_p_1 <= 1'b0;
      end else begin
        if(contextLoad_p) begin
          _zz_correctDelimiter_p_1 <= contextIn[67];
        end else begin
          if(when_deaggregatorMU_l587) begin
            _zz_correctDelimiter_p_1 <= (_zz_rxData == (~ {_zz_contextOut_1[0],_zz_contextOut_1[1],_zz_contextOut_1[2],_zz_contextOut_1[3],_zz_contextOut_1[4],_zz_contextOut_1[5],_zz_contextOut_1[6],_zz_contextOut_1[7]}));
          end
        end
      end
      if(_zz_1) begin
        _zz_correctDelimiter_p <= 22'h0;
        _zz_contextOut <= 1'b0;
      end else begin
        if(contextLoad_p) begin
          _zz_correctDelimiter_p <= contextIn[66 : 45];
          _zz_contextOut <= contextIn[44];
        end else begin
          if(when_deaggregatorMU_l599) begin
            _zz_correctDelimiter_p <= 22'h0;
            _zz_contextOut <= 1'b0;
          end else begin
            if(when_deaggregatorMU_l602) begin
              _zz_correctDelimiter_p <= (rxHTLength - 22'h000001);
            end else begin
              if(when_deaggregatorMU_l604) begin
                if(when_deaggregatorMU_l608) begin
                  _zz_correctDelimiter_p <= (_zz_correctDelimiter_p - 22'h000001);
                end
                if(when_deaggregatorMU_l611) begin
                  _zz_contextOut <= 1'b1;
                end else begin
                  if(_zz_contextOut) begin
                    _zz_contextOut <= 1'b0;
                  end
                end
              end
            end
          end
        end
      end
      if(when_deaggregatorMU_l627) begin
        _zz_rxMPDUCnt <= 8'hff;
      end else begin
        if(contextLoad_p) begin
          _zz_rxMPDUCnt <= contextIn[43 : 36];
        end else begin
          if(rxDataStart_p) begin
            _zz_rxMPDUCnt <= (_zz_rxMPDUCnt + 8'h01);
          end
        end
      end
      if(when_deaggregatorMU_l636) begin
        _zz_rxAMPDUCnt <= 2'b00;
      end else begin
        if(_zz_rxVector1Valid_p) begin
          _zz_rxAMPDUCnt <= (_zz_rxAMPDUCnt + 2'b01);
        end
      end
      if(when_deaggregatorMU_l643) begin
        _zz_contextOut_4 <= 1'b0;
      end else begin
        if(contextLoad_p) begin
          _zz_contextOut_4 <= contextIn[35];
        end else begin
          if(when_deaggregatorMU_l647) begin
            _zz_contextOut_4 <= 1'b1;
          end
        end
      end
      if(when_deaggregatorMU_l653) begin
        _zz_incorrectDelCnt <= 8'h0;
        _zz_contextOut_5 <= 1'b0;
      end else begin
        if(contextLoad_p) begin
          _zz_incorrectDelCnt <= contextIn[34 : 27];
          _zz_contextOut_5 <= contextIn[26];
        end else begin
          if(when_deaggregatorMU_l659) begin
            if(when_deaggregatorMU_l660) begin
              _zz_contextOut_5 <= 1'b0;
            end else begin
              if(when_deaggregatorMU_l662) begin
                _zz_incorrectDelCnt <= (_zz_incorrectDelCnt + 8'h01);
                _zz_contextOut_5 <= 1'b1;
              end
            end
          end
        end
      end
      if(_zz_1) begin
        _zz_rxData <= 8'h0;
        _zz_contextOut_6 <= 8'h0;
        _zz_contextOut_7 <= 8'h0;
        _zz_macPhyIfRxFifoReadEn_1 <= 2'b00;
      end else begin
        if(contextLoad_p) begin
          _zz_rxData <= contextIn[25 : 18];
          _zz_contextOut_6 <= contextIn[17 : 10];
          _zz_contextOut_7 <= contextIn[9 : 2];
          _zz_macPhyIfRxFifoReadEn_1 <= contextIn[1 : 0];
        end else begin
          if(when_deaggregatorMU_l687) begin
            _zz_rxData <= macPhyIfRxFifoData;
            _zz_contextOut_6 <= 8'h0;
            _zz_contextOut_7 <= 8'h0;
          end else begin
            if(when_deaggregatorMU_l691) begin
              _zz_rxData <= _zz_contextOut_6;
              _zz_contextOut_6 <= macPhyIfRxFifoData;
              _zz_contextOut_7 <= 8'h0;
            end else begin
              if(_zz_correctDelimiter_p_3) begin
                _zz_rxData <= _zz_contextOut_6;
                _zz_contextOut_6 <= _zz_contextOut_7;
                _zz_contextOut_7 <= 8'h0;
                _zz_macPhyIfRxFifoReadEn_1 <= (_zz_macPhyIfRxFifoReadEn_1 - 2'b01);
              end else begin
                if(_zz_when_deaggregatorMU_l687) begin
                  if(_zz_2[0]) begin
                    _zz_rxData <= macPhyIfRxFifoData;
                  end
                  if(_zz_2[1]) begin
                    _zz_contextOut_6 <= macPhyIfRxFifoData;
                  end
                  if(_zz_2[2]) begin
                    _zz_contextOut_7 <= macPhyIfRxFifoData;
                  end
                  _zz_macPhyIfRxFifoReadEn_1 <= (_zz_macPhyIfRxFifoReadEn_1 + 2'b01);
                end
              end
            end
          end
        end
      end
    end
  end


endmodule
