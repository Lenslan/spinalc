import spinal.core._

/** FSM states of deaggregatorMU with exact Verilog encodings */
object DeaggregatorMUFsm extends SpinalEnum {
  val IDLE,
      READ_RX_VECTOR1,
      VECTOR1_VALID,
      TRIG_RX_CTRL,
      TRIG_RX_CTRL_PAUSE,
      RX_AMPDU_DELIM,
      RX_AMPDU_DELIM_PAUSE,
      RX_AMPDU_DELIM_VALID,
      READ_MP_FIFO,
      READ_MP_FIFO_PAUSE,
      VECTOR2_VALID,
      RX_ERROR,
      RX_DONE = newElement()

  defaultEncoding = SpinalEnumEncoding("staticEncoding")(
    IDLE                 -> 0,
    READ_RX_VECTOR1      -> 1,
    VECTOR1_VALID        -> 2,
    TRIG_RX_CTRL         -> 3,
    TRIG_RX_CTRL_PAUSE   -> 4,
    RX_AMPDU_DELIM       -> 5,
    RX_AMPDU_DELIM_PAUSE -> 6,
    RX_AMPDU_DELIM_VALID -> 7,
    READ_MP_FIFO         -> 8,
    READ_MP_FIFO_PAUSE   -> 9,
    VECTOR2_VALID        -> 11,
    RX_ERROR             -> 13,
    RX_DONE              -> 14
  )
}

/**
 * 179-bit context snapshot Bundle.
 * Fields are declared in LSB-to-MSB order because SpinalHDL's `Bundle.asBits`
 * and `Bundle.assignFromBits` pack/unpack starting from index 0 at LSB,
 * matching Verilog MSB-to-LSB `{deaggregatorMUCs, ..., buffer[0], buffer[1], buffer[2], bufferCnt}`.
 */
case class DeaggregatorMUContext() extends Bundle {
  val bufferCnt            = UInt(2 bits)         // [1:0]
  val buffer2              = Bits(8 bits)         // [9:2]
  val buffer1              = Bits(8 bits)         // [17:10]
  val buffer0              = Bits(8 bits)         // [25:18]
  val incDelFound          = Bool()               // [26]
  val incorrectDelCnt      = UInt(8 bits)         // [34:27]
  val inDelimiter          = Bool()               // [35]
  val rxMPDUCnt            = UInt(8 bits)         // [43:36]
  val ampduByteCntEnd      = Bool()               // [44]
  val ampduByteCnt         = UInt(22 bits)        // [66:45]
  val crcOk                = Bool()               // [67]
  val crcCalc              = Bits(8 bits)         // [75:68]
  val crcByteCnt           = UInt(2 bits)         // [77:76]
  val rxEOFTag             = Bool()               // [78]
  val rxFirstDelimiterDone = Bool()               // [79]
  val rxSMPDU              = Bool()               // [80]
  val frameRcvedFlag       = Bool()               // [81]
  val mpduLength           = UInt(14 bits)        // [95:82]
  val rxVector1UserSpec    = Bits(64 bits)        // [159:96]
  val byteCntEnd           = Bool()               // [160]
  val rxByteCnt            = UInt(14 bits)        // [174:161]
  val deaggregatorMUCs     = DeaggregatorMUFsm()  // [178:175]
}

/** Top level of deaggregatorMU module */
class deaggregatorMU extends Component {
  import DeaggregatorMUFsm._

  val io = new Bundle {
    // Clock and reset
    val macCoreRxClk             = in  Bool()        // MAC Core Receive Clock
    val macCoreClkHardRst_n      = in  Bool()        // Hard Reset of the MAC Core Clock domain, active low
    val macCoreClkSoftRst_n      = in  Bool()        // Soft Reset of the MAC Core Clock domain, active low

    // RX Path MU Arbiter interface
    val contextInit_p            = in  Bool()        // context initialisation request
    val contextLoad_p            = in  Bool()        // context load request
    val coreEnable               = in  Bool()        // multi-user core enable
    val coreBusy                 = out Bool()        // multi-user core is busy
    val coreHalt_p               = out Bool()        // multi-user core halt pulse
    val coreDone_p               = out Bool()        // multi-user core done pulse
    val coreAbort                = in  Bool()        // multi-user core abort request
    val macPhyIfRxEnd            = in  Bool()        // macPhyIfRxEnd_p pulse capture
    val macPhyIfRxErr            = in  Bool()        // macPhyIfRxErr_p pulse capture
    val macPhyIfOverflowErr      = in  Bool()        // macPHYIFOverflow pulse capture

    // MAC Controller
    val rxVector1Valid_p         = out Bool()        // Rx vector 1 is available
    val deaggregatorMUCsIsIdle   = out Bool()        // Indicate that the deaggregator is waiting for a reception
    val ampduCorrectRcved_p      = out Bool()        // A-MPDU received correctly
    val ampduIncorrectRcved_p    = out Bool()        // A-MPDU not received correctly
    val rxSMPDU                  = out Bool()        // Detect EOF bit in delimiter in Single MPDU
    val incorrectDelCnt          = out UInt(8 bits)  // Count the number of incorrect delimiter

    // RX Controller
    val correctRcved_p           = in  Bool()        // Frame received correctly
    val rxMCS                    = out Bits(7 bits)  // MCS
    val rxNss                    = out Bits(3 bits)  // Number of Spatial stream
    val rxFecCoding              = out Bool()        // FEC Coding
    val rxHTLength               = out UInt(22 bits) // HT length
    val rxStaId                  = out Bits(11 bits) // STA ID
    val rxDcm                    = out Bool()        // Dual Carrier Modulation
    val rxData                   = out Bits(8 bits)  // Rx data from MAC-PHY interface FIFO
    val rxDataValid              = out Bool()        // Rx data valid
    val rxDataReady              = in  Bool()        // Rx data Ready
    val rxDataAlmReady           = in  Bool()        // RX data almost ready, do not pause exchange
    val rxDataStart_p            = out Bool()        // Start of data flow
    val rxDataEnd_p              = out Bool()        // End of data flow
    val rxDataError_p            = out Bool()        // Rx Data error (length null)
    val rxByteCnt                = out UInt(14 bits) // Rx byte counter
    val rxMpduLength             = out UInt(14 bits) // Full Rx MPDU Length
    val rxNDP                    = out Bool()        // Indicate that the received frame is a Null Data Packet
    val correctDelimiter_p       = out Bool()        // Indicate the correct Delimiter is found
    val rxMPDUCnt                = out UInt(8 bits)  // Count the number of MPDU detected
    val rxAMPDUCnt               = out UInt(2 bits)  // Counter incremented at each A-MPDU reception
    val rxVector1UserSpec        = out Bits(64 bits) // received Vector 1 User Specific fields
    val rxVector2Valid_p         = out Bool()        // Rx vector 2 is available

    // BA Controller
    val rxEOFTag                 = out Bool()        // detect EOF/Tag field in the AMPDU delimiter

    // MAC-PHY interface
    val macPhyIfRxFifoData       = in  Bits(8 bits)  // MAC-PHY interface FIFO data
    val macPhyIfRxFifoReadEn     = out Bool()        // Read command to MAC-PHY interface FIFO
    val macPhyIfRxFifoEmpty      = in  Bool()        // MAC-PHY interface FIFO is empty
    val macPhyIfRxErr_p          = in  Bool()        // Rx error from MAC-PHY interface resynchronized
    val rxDSSS                   = out Bool()        // Indicate the current reception is DSSS/CCK

    // Register interface
    val maxAllowedLength         = in  UInt(22 bits) // Filter frames whose length is greater than this length

    // Context Interface
    val contextIn                = in  Bits(179 bits) // Context Input
    val contextOut               = out Bits(179 bits) // Context Output

    // Debug ports
    val debugPortDeaggregator    = out Bits(16 bits) // Debug port for validation
    val debugPortDeaggregator2   = out Bits(16 bits) // Debug port for validation2
    val debugPortDeaggregatorFsm = out Bits(4 bits)  // Deaggregator FSM for validation
  }

  // Keep exact Verilog port names without `io_` prefix
  noIoPrefix()

  val macCoreRxDomain = ClockDomain(
    clock  = io.macCoreRxClk,
    reset  = io.macCoreClkHardRst_n,
    config = ClockDomainConfig(
      clockEdge        = RISING,
      resetKind        = ASYNC,
      resetActiveLevel = LOW
    )
  )

  new ClockingArea(macCoreRxDomain) {
    val softResetOrInit = !io.macCoreClkSoftRst_n || io.contextInit_p

    // Context Input unpacking
    val contextCt = DeaggregatorMUContext()
    contextCt.assignFromBits(io.contextIn)

    // =========================================================================
    // Internal Signals & Registers
    // =========================================================================
    val deaggregatorMUCs      = Reg(DeaggregatorMUFsm()) init (IDLE)
    val deaggregatorMUNs      = DeaggregatorMUFsm()

    val rxByteCnt             = Reg(UInt(14 bits)) init (0)
    val byteCntEnd            = RegInit(False)
    val rxByteCntInc          = rxByteCnt + 1

    val rxFifoReadEnDel1      = RegInit(False)

    val rxVector1UserSpec     = Reg(Bits(64 bits)) init (0)
    val mpduLength            = Reg(UInt(14 bits)) init (0)
    val rxVector1UserSpecLastIndex = U(7, 3 bits)

    val ampduByteCnt          = Reg(UInt(22 bits)) init (0)
    val ampduByteCntEnd       = RegInit(False)

    val crcOk                 = RegInit(False)
    val crcByteCnt            = Reg(UInt(2 bits)) init (0)
    val crcCalc               = Reg(Bits(8 bits)) init (B"8'hFF")
    val crcCalcInv            = ~crcCalc.reversed

    val frameRcvedFlag        = RegInit(False)
    val ampduCorrectRcved_p   = RegInit(False)
    val ampduIncorrectRcved_p = RegInit(False)
    val rxSMPDU               = RegInit(False)
    val rxFirstDelimiterDone  = RegInit(False)
    val rxEOFTag              = RegInit(False)
    val rxVector1Valid_p      = RegInit(False)

    val rxMPDUCnt             = Reg(UInt(8 bits)) init (U"8'hFF")
    val rxAMPDUCnt            = Reg(UInt(2 bits)) init (0)
    val inDelimiter           = RegInit(False)
    val incorrectDelCnt       = Reg(UInt(8 bits)) init (0)
    val incDelFound           = RegInit(False)

    val buffer                = Vec.fill(3)(Reg(Bits(8 bits)) init (0))
    val bufferCnt             = Reg(UInt(2 bits)) init (0)
    val bufferEmpty           = (bufferCnt === 0)
    val bufferFull            = (bufferCnt === 3)
    val bufferIn              = io.macPhyIfRxFifoData
    val bufferRd              = Bool()
    val bufferWr              = !bufferFull && rxFifoReadEnDel1

    // Bind registered outputs
    io.rxVector1Valid_p      := rxVector1Valid_p
    io.ampduCorrectRcved_p   := ampduCorrectRcved_p
    io.ampduIncorrectRcved_p := ampduIncorrectRcved_p
    io.rxSMPDU               := rxSMPDU
    io.incorrectDelCnt       := incorrectDelCnt
    io.rxByteCnt             := rxByteCnt
    io.rxMPDUCnt             := rxMPDUCnt
    io.rxAMPDUCnt            := rxAMPDUCnt
    io.rxVector1UserSpec     := rxVector1UserSpec
    io.rxEOFTag              := rxEOFTag

    // =========================================================================
    // Arbiter interface
    // =========================================================================
    val arbiter = new Area {
      def isIdleOrPause(state: SpinalEnumCraft[DeaggregatorMUFsm.type]): Bool =
        state === IDLE ||
        state === TRIG_RX_CTRL_PAUSE ||
        state === RX_AMPDU_DELIM_PAUSE ||
        state === READ_MP_FIFO_PAUSE

      io.coreBusy   := !isIdleOrPause(deaggregatorMUCs)
      io.coreHalt_p := io.coreBusy && isIdleOrPause(deaggregatorMUNs)
      io.coreDone_p := (deaggregatorMUCs === RX_DONE)
    }

    // =========================================================================
    // deaggregatorMU FSM Current State & Next State Logic
    // =========================================================================
    val fsm = new Area {
      when(softResetOrInit) {
        deaggregatorMUCs := IDLE
      } elsewhen (io.contextLoad_p) {
        deaggregatorMUCs := contextCt.deaggregatorMUCs
      } otherwise {
        deaggregatorMUCs := deaggregatorMUNs
      }

      io.deaggregatorMUCsIsIdle := (deaggregatorMUCs === IDLE)

      val unexpectedRxEnd =
        io.coreBusy &&
        (deaggregatorMUCs =/= IDLE) &&
        (deaggregatorMUCs =/= VECTOR2_VALID) &&
        (deaggregatorMUCs =/= RX_ERROR) &&
        (deaggregatorMUCs =/= RX_DONE) &&
        io.macPhyIfRxFifoEmpty && io.macPhyIfRxEnd && bufferEmpty && !bufferWr

      when(deaggregatorMUCs =/= RX_DONE && io.coreBusy && io.coreAbort) {
        deaggregatorMUNs := RX_DONE
      } elsewhen (deaggregatorMUCs =/= RX_DONE && io.coreBusy && (io.macPhyIfRxErr || io.macPhyIfOverflowErr)) {
        deaggregatorMUNs := RX_DONE
      } elsewhen (unexpectedRxEnd) {
        deaggregatorMUNs := RX_ERROR
      } otherwise {
        switch(deaggregatorMUCs) {
          is(IDLE) {
            when(io.coreEnable) {
              deaggregatorMUNs := READ_RX_VECTOR1
            } otherwise {
              deaggregatorMUNs := IDLE
            }
          }
          is(READ_RX_VECTOR1) {
            when(byteCntEnd && bufferRd) {
              deaggregatorMUNs := VECTOR1_VALID
            } otherwise {
              deaggregatorMUNs := READ_RX_VECTOR1
            }
          }
          is(VECTOR1_VALID) {
            deaggregatorMUNs := RX_AMPDU_DELIM
          }
          is(RX_AMPDU_DELIM) {
            when(!io.coreEnable && !io.macPhyIfRxFifoReadEn && io.macPhyIfRxFifoEmpty && bufferEmpty) {
              deaggregatorMUNs := RX_AMPDU_DELIM_PAUSE
            } elsewhen (bufferRd && ampduByteCntEnd) {
              deaggregatorMUNs := VECTOR2_VALID
            } elsewhen (io.correctDelimiter_p) {
              deaggregatorMUNs := RX_AMPDU_DELIM_VALID
            } otherwise {
              deaggregatorMUNs := RX_AMPDU_DELIM
            }
          }
          is(RX_AMPDU_DELIM_PAUSE) {
            when(io.coreEnable) {
              deaggregatorMUNs := RX_AMPDU_DELIM
            } otherwise {
              deaggregatorMUNs := RX_AMPDU_DELIM_PAUSE
            }
          }
          is(RX_AMPDU_DELIM_VALID) {
            deaggregatorMUNs := TRIG_RX_CTRL_PAUSE
          }
          is(TRIG_RX_CTRL_PAUSE) {
            when(io.coreEnable) {
              deaggregatorMUNs := TRIG_RX_CTRL
            } otherwise {
              deaggregatorMUNs := TRIG_RX_CTRL_PAUSE
            }
          }
          is(TRIG_RX_CTRL) {
            deaggregatorMUNs := READ_MP_FIFO
          }
          is(READ_MP_FIFO) {
            val pausePossible =
              (io.macPhyIfRxFifoEmpty && bufferEmpty) ||
              (!io.rxDataReady && !io.rxDataAlmReady)

            when(!io.coreEnable && !io.macPhyIfRxFifoReadEn && pausePossible) {
              deaggregatorMUNs := READ_MP_FIFO_PAUSE
            } elsewhen (io.rxDataValid && io.rxDataReady && byteCntEnd && !ampduByteCntEnd) {
              deaggregatorMUNs := RX_AMPDU_DELIM
            } elsewhen (io.rxDataValid && io.rxDataReady && ampduByteCntEnd) {
              deaggregatorMUNs := VECTOR2_VALID
            } otherwise {
              deaggregatorMUNs := READ_MP_FIFO
            }
          }
          is(READ_MP_FIFO_PAUSE) {
            when(io.coreEnable) {
              deaggregatorMUNs := READ_MP_FIFO
            } otherwise {
              deaggregatorMUNs := READ_MP_FIFO_PAUSE
            }
          }
          is(VECTOR2_VALID) {
            deaggregatorMUNs := RX_DONE
          }
          is(RX_ERROR) {
            deaggregatorMUNs := RX_DONE
          }
          is(RX_DONE) {
            deaggregatorMUNs := IDLE
          }

        }
      }
    }

    // =========================================================================
    // Byte Counter control & FIFO read enable delay
    // =========================================================================
    val byteCounter = new Area {
      when(softResetOrInit) {
        rxByteCnt  := 0
        byteCntEnd := False
      } elsewhen (io.contextLoad_p) {
        rxByteCnt  := contextCt.rxByteCnt
        byteCntEnd := contextCt.byteCntEnd
      } otherwise {
        when(deaggregatorMUCs === IDLE || deaggregatorMUCs === RX_DONE) {
          rxByteCnt  := 0
          byteCntEnd := False
        } otherwise {
          // Set counter for RX data
          when(deaggregatorMUCs === TRIG_RX_CTRL && mpduLength =/= 0) {
            rxByteCnt := mpduLength - 1
          }

          // Increment counter for RX Vector 1
          when(bufferRd && deaggregatorMUCs === READ_RX_VECTOR1) {
            val lastIdxExt = rxVector1UserSpecLastIndex.resize(14 bits)
            when(rxByteCnt =/= lastIdxExt) {
              rxByteCnt := rxByteCntInc
            }
            when(rxByteCntInc === lastIdxExt) {
              byteCntEnd := True
            } elsewhen (byteCntEnd) {
              byteCntEnd := False
            }
          }

          // Decrement counter for RX data
          when(io.rxDataValid && io.rxDataReady && deaggregatorMUCs === READ_MP_FIFO) {
            when(rxByteCnt =/= 0 && !(byteCntEnd || ampduByteCntEnd)) {
              rxByteCnt := rxByteCnt - 1
            }
            when(rxByteCnt === 1) {
              byteCntEnd := True
            } elsewhen (byteCntEnd || ampduByteCntEnd) {
              byteCntEnd := False
            }
          }
        }
      }

      // macPhyIfRxFifoReadEn delayed by 1 cc due to MAC PHY IF FIFO latency
      when(softResetOrInit) {
        rxFifoReadEnDel1 := False
      } otherwise {
        rxFifoReadEnDel1 := io.macPhyIfRxFifoReadEn
      }
    }

    // =========================================================================
    // RX Vectors capture & parameter extraction
    // =========================================================================
    val rxVectors = new Area {
      when(softResetOrInit) {
        rxVector1UserSpec := 0
        mpduLength        := 0
      } elsewhen (io.contextLoad_p) {
        rxVector1UserSpec := contextCt.rxVector1UserSpec
        mpduLength        := contextCt.mpduLength
      } otherwise {
        // Update length with individual A-MPDU length
        when(deaggregatorMUCs === RX_AMPDU_DELIM && bufferRd && crcByteCnt === 0) {
          mpduLength := (buffer(0)(3 downto 2) ## B(0, 8 bits) ## buffer(0)(7 downto 4)).asUInt
        } elsewhen (deaggregatorMUCs === RX_AMPDU_DELIM && bufferRd && crcByteCnt === 1) {
          mpduLength(11 downto 4) := buffer(0).asUInt
        }

        // Capture RX_VECTOR1 bytes
        when(bufferRd && deaggregatorMUCs === READ_RX_VECTOR1) {
          switch(rxByteCnt(2 downto 0)) {
            for (i <- 0 until 8) {
              is(U(i, 3 bits)) {
                rxVector1UserSpec(i * 8, 8 bits) := buffer(0)
              }
            }
          }
        }
      }

      // Parameters extraction from Rx Vector 1 User Specific fields
      val rxVector1UserSpecMem = rxVector1UserSpec.subdivideIn(8 bits)

      io.rxMCS        := B(0, 3 bits) ## rxVector1UserSpecMem(0)(3 downto 0)
      io.rxDcm        := rxVector1UserSpecMem(1)(3)
      io.rxNss        := rxVector1UserSpecMem(1)(6 downto 4)
      io.rxFecCoding  := rxVector1UserSpecMem(1)(7)
      io.rxHTLength   := (rxVector1UserSpecMem(4)(5 downto 0) ## rxVector1UserSpecMem(3) ## rxVector1UserSpecMem(2)).asUInt
      io.rxStaId      := rxVector1UserSpecMem(7)(2 downto 0) ## rxVector1UserSpecMem(6)
      io.rxDSSS       := False // Always '0' in HE-TB
      io.rxMpduLength := mpduLength
      io.rxNDP        := False // Always '0' in HE-TB
    }

    // =========================================================================
    // Trigger to RX Controller & MAC-PHY FIFO Read Enable
    // =========================================================================
    val rxCtrlTrigger = new Area {
      io.rxDataStart_p    := (deaggregatorMUCs === TRIG_RX_CTRL) && !io.macPhyIfRxErr_p && !io.macPhyIfRxErr
      io.rxDataEnd_p      := (deaggregatorMUCs === READ_MP_FIFO) && io.rxDataValid && io.rxDataReady && byteCntEnd
      io.rxDataError_p    := (deaggregatorMUCs === RX_ERROR)
      io.rxVector2Valid_p := (deaggregatorMUCs === VECTOR2_VALID)
      io.rxData           := buffer(0)
      io.rxDataValid      := !bufferEmpty && (deaggregatorMUCs === READ_MP_FIFO)

      val inFifoReadState =
        (deaggregatorMUCs === READ_RX_VECTOR1) ||
        (deaggregatorMUCs === RX_AMPDU_DELIM) ||
        (deaggregatorMUCs === READ_MP_FIFO)

      io.macPhyIfRxFifoReadEn := inFifoReadState && !(
        io.macPhyIfRxFifoEmpty ||
        (bufferCnt(1) && rxFifoReadEnDel1) ||
        bufferFull
      )
    }

    // =========================================================================
    // Triggers to MAC Controller
    // =========================================================================
    val macCtrlTrigger = new Area {
      when(softResetOrInit) {
        frameRcvedFlag        := False
        ampduIncorrectRcved_p := False
        ampduCorrectRcved_p   := False
        rxSMPDU               := False
        rxFirstDelimiterDone  := False
        rxEOFTag              := False
      } elsewhen (io.contextLoad_p) {
        frameRcvedFlag       := contextCt.frameRcvedFlag
        rxSMPDU              := contextCt.rxSMPDU
        rxFirstDelimiterDone := contextCt.rxFirstDelimiterDone
        rxEOFTag             := contextCt.rxEOFTag
      } otherwise {
        // A-MPDU received pulse generation
        when(deaggregatorMUCs === VECTOR2_VALID) {
          ampduIncorrectRcved_p := !(frameRcvedFlag || io.correctRcved_p)
          ampduCorrectRcved_p   :=  (frameRcvedFlag || io.correctRcved_p)
        } elsewhen (deaggregatorMUCs === RX_ERROR) {
          ampduIncorrectRcved_p := True
          ampduCorrectRcved_p   := False
        } otherwise {
          ampduIncorrectRcved_p := False
          ampduCorrectRcved_p   := False
        }

        // Detection of bit EOF
        when(deaggregatorMUCs === RX_AMPDU_DELIM && crcByteCnt === 0 && bufferRd) {
          rxEOFTag := buffer(0)(0)
        } elsewhen (deaggregatorMUCs =/= IDLE && deaggregatorMUNs === IDLE) {
          rxEOFTag := False
        }

        // Single MPDU flag
        when(deaggregatorMUCs === RX_AMPDU_DELIM_VALID) {
          rxFirstDelimiterDone := True
          rxSMPDU              := !rxFirstDelimiterDone && rxEOFTag
        } elsewhen (deaggregatorMUCs === RX_DONE) {
          rxSMPDU              := False
          rxFirstDelimiterDone := False
        }

        // Frame received flag
        when(deaggregatorMUCs === IDLE || deaggregatorMUCs === VECTOR2_VALID) {
          frameRcvedFlag := False
        } elsewhen (io.correctRcved_p) {
          frameRcvedFlag := True
        }
      }

      // Inform MAC Controller that RX Vectors 1 are available
      when(softResetOrInit) {
        rxVector1Valid_p := False
      } otherwise {
        rxVector1Valid_p := (deaggregatorMUCs === VECTOR1_VALID)
      }
    }

    // =========================================================================
    // A-MPDU & CRC-8 Logic (polynomial x8 + x2 + x1 + 1)
    // =========================================================================
    val ampdu = new Area {
      val signatureFound = (deaggregatorMUCs === RX_AMPDU_DELIM) && (buffer(0) === B"8'h4E")
      val mpduLengthExt  = mpduLength.resize(22 bits)

      io.correctDelimiter_p :=
        (deaggregatorMUCs === RX_AMPDU_DELIM) &&
        signatureFound &&
        (crcByteCnt === 3) &&
        crcOk &&
        bufferRd &&
        (mpduLength >= 8) && // at least FrameControl, DurationID & FCS Field
        (mpduLengthExt <= ampduByteCnt) &&
        (mpduLengthExt <  io.rxHTLength) &&
        (mpduLengthExt <= io.maxAllowedLength)

      // CRC byte counter
      when(softResetOrInit) {
        crcByteCnt := 0
      } elsewhen (io.contextLoad_p) {
        crcByteCnt := contextCt.crcByteCnt
      } elsewhen (deaggregatorMUCs === IDLE || (crcByteCnt === 3 && bufferRd)) {
        crcByteCnt := 0
      } elsewhen ((deaggregatorMUCs === RX_AMPDU_DELIM || deaggregatorMUCs === READ_MP_FIFO) && bufferRd) {
        crcByteCnt := crcByteCnt + 1
      }

      // CRC 8-bit calculation
      when(softResetOrInit) {
        crcCalc := B"8'hFF"
      } elsewhen (io.contextLoad_p) {
        crcCalc := contextCt.crcCalc
      } elsewhen (deaggregatorMUCs === IDLE || (crcByteCnt === 3 && bufferRd)) {
        crcCalc := B"8'hFF"
      } elsewhen (deaggregatorMUCs === RX_AMPDU_DELIM && bufferRd && crcByteCnt < 2) {
        val d = buffer(0)
        crcCalc(0) := d(0) ^ d(1) ^ d(7) ^ crcCalc(0) ^ crcCalc(6) ^ crcCalc(7)
        crcCalc(1) := d(1) ^ d(6) ^ d(7) ^ crcCalc(0) ^ crcCalc(1) ^ crcCalc(6)
        crcCalc(2) := d(1) ^ d(5) ^ d(6) ^ d(7) ^ crcCalc(0) ^ crcCalc(1) ^ crcCalc(2) ^ crcCalc(6)
        crcCalc(3) := d(0) ^ d(4) ^ d(5) ^ d(6) ^ crcCalc(1) ^ crcCalc(2) ^ crcCalc(3) ^ crcCalc(7)
        crcCalc(4) := d(3) ^ d(4) ^ d(5) ^ crcCalc(2) ^ crcCalc(3) ^ crcCalc(4)
        crcCalc(5) := d(2) ^ d(3) ^ d(4) ^ crcCalc(3) ^ crcCalc(4) ^ crcCalc(5)
        crcCalc(6) := d(1) ^ d(2) ^ d(3) ^ crcCalc(4) ^ crcCalc(5) ^ crcCalc(6)
        crcCalc(7) := d(0) ^ d(1) ^ d(2) ^ crcCalc(5) ^ crcCalc(6) ^ crcCalc(7)
      }

      // CRC Ok generation
      when(softResetOrInit) {
        crcOk := False
      } elsewhen (io.contextLoad_p) {
        crcOk := contextCt.crcOk
      } elsewhen (bufferRd && crcByteCnt === 2) {
        crcOk := (buffer(0) === crcCalcInv)
      }

      // A-MPDU Byte Counter control
      when(softResetOrInit) {
        ampduByteCnt    := 0
        ampduByteCntEnd := False
      } elsewhen (io.contextLoad_p) {
        ampduByteCnt    := contextCt.ampduByteCnt
        ampduByteCntEnd := contextCt.ampduByteCntEnd
      } otherwise {
        when(deaggregatorMUCs === IDLE || deaggregatorMUCs === RX_DONE) {
          ampduByteCnt    := 0
          ampduByteCntEnd := False
        } elsewhen (deaggregatorMUCs === VECTOR1_VALID) {
          ampduByteCnt := io.rxHTLength - 1
        } elsewhen (
          (bufferRd && deaggregatorMUCs === RX_AMPDU_DELIM) ||
          (io.rxDataValid && io.rxDataReady && deaggregatorMUCs === READ_MP_FIFO)
        ) {
          when(ampduByteCnt =/= 0) {
            ampduByteCnt := ampduByteCnt - 1
          }
          when(ampduByteCnt === 1) {
            ampduByteCntEnd := True
          } elsewhen (ampduByteCntEnd) {
            ampduByteCntEnd := False
          }
        }
      }
    }

    // =========================================================================
    // Statistics
    // =========================================================================
    val maxLengthExceeded_p = (deaggregatorMUCs === VECTOR1_VALID) && (io.rxHTLength > io.maxAllowedLength)

    val statistics = new Area {
      // received MPDU counter
      when(rxVector1Valid_p || io.contextInit_p) {
        rxMPDUCnt := U"8'hFF"
      } elsewhen (io.contextLoad_p) {
        rxMPDUCnt := contextCt.rxMPDUCnt
      } elsewhen (io.rxDataStart_p) {
        rxMPDUCnt := rxMPDUCnt + 1
      }

      // received A-MPDU counter
      when(!io.macCoreClkSoftRst_n) {
        rxAMPDUCnt := 0
      } elsewhen (rxVector1Valid_p) {
        rxAMPDUCnt := rxAMPDUCnt + 1
      }

      // Flag indicating the end of the AMPDU delimiter
      when(deaggregatorMUCs =/= RX_AMPDU_DELIM || io.contextInit_p) {
        inDelimiter := False
      } elsewhen (io.contextLoad_p) {
        inDelimiter := contextCt.inDelimiter
      } elsewhen (bufferRd && crcByteCnt === 0) {
        inDelimiter := True
      }

      // incorrect Delimiter counter
      // An immediately repeated CRC error within an A-MPDU is not counted.
      when(deaggregatorMUCs === IDLE || io.contextInit_p) {
        incorrectDelCnt := 0
        incDelFound     := False
      } elsewhen (io.contextLoad_p) {
        incorrectDelCnt := contextCt.incorrectDelCnt
        incDelFound     := contextCt.incDelFound
      } elsewhen (inDelimiter && bufferRd) {
        when(deaggregatorMUCs === RX_AMPDU_DELIM_VALID) {
          incDelFound := False
        } elsewhen (!incDelFound && mpduLength =/= 0 && crcByteCnt === 3) {
          incorrectDelCnt := incorrectDelCnt + 1
          incDelFound     := True
        }
      }
    }

    // =========================================================================
    // Data Buffer (3-byte shift FIFO)
    // =========================================================================
    val dataBuffer = new Area {
      bufferRd := !bufferEmpty && (
        (deaggregatorMUCs === READ_RX_VECTOR1) ||
        (deaggregatorMUCs === READ_MP_FIFO && io.rxDataValid && io.rxDataReady) ||
        (deaggregatorMUCs === RX_AMPDU_DELIM)
      )

      when(softResetOrInit) {
        buffer.foreach(_ := 0)
        bufferCnt := 0
      } elsewhen (io.contextLoad_p) {
        buffer(0) := contextCt.buffer0
        buffer(1) := contextCt.buffer1
        buffer(2) := contextCt.buffer2
        bufferCnt := contextCt.bufferCnt
      } elsewhen (bufferRd && bufferWr && bufferCnt === 1) {
        buffer(0) := bufferIn
        buffer(1) := 0
        buffer(2) := 0
      } elsewhen (bufferRd && bufferWr && bufferCnt === 2) {
        buffer(0) := buffer(1)
        buffer(1) := bufferIn
        buffer(2) := 0
      } elsewhen (bufferRd) {
        buffer(0) := buffer(1)
        buffer(1) := buffer(2)
        buffer(2) := 0
        bufferCnt := bufferCnt - 1
      } elsewhen (bufferWr) {
        buffer(bufferCnt) := bufferIn
        bufferCnt         := bufferCnt + 1
      }
    }

    // =========================================================================
    // Context Output Mapping
    // =========================================================================
    val contextMapping = new Area {
      val contextPack = DeaggregatorMUContext()
      contextPack.deaggregatorMUCs     := deaggregatorMUCs
      contextPack.rxByteCnt            := rxByteCnt
      contextPack.byteCntEnd           := byteCntEnd
      contextPack.rxVector1UserSpec    := rxVector1UserSpec
      contextPack.mpduLength           := mpduLength
      contextPack.frameRcvedFlag       := frameRcvedFlag
      contextPack.rxSMPDU              := rxSMPDU
      contextPack.rxFirstDelimiterDone := rxFirstDelimiterDone
      contextPack.rxEOFTag             := rxEOFTag
      contextPack.crcByteCnt           := crcByteCnt
      contextPack.crcCalc              := crcCalc
      contextPack.crcOk                := crcOk
      contextPack.ampduByteCnt         := ampduByteCnt
      contextPack.ampduByteCntEnd      := ampduByteCntEnd
      contextPack.rxMPDUCnt            := rxMPDUCnt
      contextPack.inDelimiter          := inDelimiter
      contextPack.incorrectDelCnt      := incorrectDelCnt
      contextPack.incDelFound          := incDelFound
      contextPack.buffer0              := buffer(0)
      contextPack.buffer1              := buffer(1)
      contextPack.buffer2              := buffer(2)
      contextPack.bufferCnt            := bufferCnt

      io.contextOut := contextPack.asBits
    }

    // =========================================================================
    // Debug Ports
    // =========================================================================
    val debug = new Area {
      io.debugPortDeaggregator := (
        maxLengthExceeded_p ##
        False ##
        False ##
        True ##
        io.macPhyIfRxFifoEmpty ##
        io.macPhyIfRxFifoReadEn ##
        io.coreEnable ##
        io.coreAbort ##
        io.ampduCorrectRcved_p ##
        io.ampduIncorrectRcved_p ##
        io.correctRcved_p ##
        io.rxDataReady ##
        io.rxVector2Valid_p ##
        io.rxDataError_p ##
        io.rxDataEnd_p ##
        io.rxDataStart_p
      )

      val debugMCS = io.rxNss ## io.rxMCS(3 downto 0)

      io.debugPortDeaggregator2 := (
        B(0, 3 bits) ## // 3
        debugMCS ##     // 7
        B(0, 3 bits) ## // 3
        False ##        // 1
        True ##         // 1
        False           // 1
      )

      io.debugPortDeaggregatorFsm := deaggregatorMUCs.asBits
    }
  }
}

object deaggregatorMUVerilog extends App {
  SpinalVerilog(new deaggregatorMU)
}
