# Anótalo — S3.

# Bucket temporal del audio que procesa Transcribe; el nombre incluye la
# cuenta porque los nombres de bucket son globales.
resource "aws_s3_bucket" "audio" {
  bucket        = "anotalo-audio-${data.aws_caller_identity.actual.account_id}"
  force_destroy = true # audio efímero: que el destroy no se trabe

  tags = {
    Uso = "audio-temporal-transcribe"
  }
}

resource "aws_s3_bucket_public_access_block" "audio" {
  bucket = aws_s3_bucket.audio.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "audio" {
  bucket = aws_s3_bucket.audio.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# El audio es dato personal: solo transporte cifrado.
data "aws_iam_policy_document" "audio_solo_tls" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    resources = [
      aws_s3_bucket.audio.arn,
      "${aws_s3_bucket.audio.arn}/*",
    ]
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "audio_solo_tls" {
  bucket = aws_s3_bucket.audio.id
  policy = data.aws_iam_policy_document.audio_solo_tls.json
}

# Transcribe por lote exige el medio en S3; el audio sobrevive máximo 1 día.
resource "aws_s3_bucket_lifecycle_configuration" "audio" {
  bucket = aws_s3_bucket.audio.id

  rule {
    id     = "expirar-audio"
    status = "Enabled"

    filter {}

    expiration {
      days = 1
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}
